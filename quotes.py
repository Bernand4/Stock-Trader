"""Live quote lookup.

Prices come from Yahoo Finance through yfinance. No API key is required.
"""

from __future__ import annotations

import contextlib
import io
import math
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import yfinance as yf


class QuoteError(RuntimeError):
    """A symbol could not be priced."""


def normalize_symbol(symbol: str) -> str:
    if not isinstance(symbol, str):
        raise QuoteError(f"Symbol must be a string, got {type(symbol).__name__}")
    cleaned = symbol.strip().upper()
    if not cleaned or len(cleaned) > 12:
        raise QuoteError(f"Invalid symbol: {symbol!r}")
    if any(not (char.isalnum() or char in ".-") for char in cleaned):
        raise QuoteError(f"Invalid symbol: {symbol!r}")
    return cleaned


def _as_price(value, symbol: str):
    """Return a positive rounded price, or None when this source has nothing usable."""
    if value is None or value == "":
        return None
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or price <= 0:
        return None
    return round(price, 2)


def _fast_price(ticker):
    fast = getattr(ticker, "fast_info", None)
    if fast is None:
        return None
    try:
        return fast["last_price"]
    except Exception:
        return getattr(fast, "last_price", None)


def _info_price(ticker):
    try:
        info = ticker.info or {}
    except Exception:
        return None
    if not isinstance(info, dict):
        return None
    for key in ("currentPrice", "regularMarketPrice", "previousClose"):
        if info.get(key):
            return info.get(key)
    return None


def fetch_last_price(symbol: str, ticker_factory=None) -> float:
    """Return the latest price for ``symbol``.

    ``ticker_factory`` defaults to ``yfinance.Ticker`` and exists so tests can
    supply a fake without touching the network.
    """
    cleaned = normalize_symbol(symbol)
    factory = yf.Ticker if ticker_factory is None else ticker_factory
    # yfinance writes HTTP failures to the console. Keep that chatter out of
    # the report; the caller gets a QuoteError instead.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            ticker = factory(cleaned)
        except QuoteError:
            raise
        except Exception as exc:
            raise QuoteError(f"Failed to fetch {cleaned}: {exc}") from exc

        for reader in (_fast_price, _info_price):
            try:
                raw = reader(ticker)
            except Exception:
                raw = None
            price = _as_price(raw, cleaned)
            if price is not None:
                return price
    raise QuoteError(f"No price returned for {cleaned}")


# A same-day daily bar is an official close only at or after the US cash close.
# Before that, its Close is the latest print. This helper never reads that print.
MARKET_CLOSE = time(16, 0)
EASTERN = ZoneInfo("America/New_York")
CLOSE_SOURCE = "yfinance history Close"
_CLOSE_PERIOD = "1mo"


def _as_eastern(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=EASTERN)
    return moment.astimezone(EASTERN)


def _parse_bar_time(value):
    """Return a timezone-aware Eastern timestamp, or None when the bar has none."""
    if value is None:
        return None
    to_pydatetime = getattr(value, "to_pydatetime", None)
    if callable(to_pydatetime):
        try:
            value = to_pydatetime()
        except Exception:
            return None
    if isinstance(value, datetime):
        return _as_eastern(value)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=EASTERN)
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _as_eastern(parsed)


def _session_complete(bar_time: datetime, now: datetime) -> bool:
    """True when a daily bar is a finished session, not today's live print.

    Daily bars are dated at the session, often at midnight. A bar dated today
    is complete at or after 16:00 ET. An earlier bar is already complete.
    A bar timestamped after ``now`` is ignored by the caller.
    """
    bar_et = _as_eastern(bar_time)
    now_et = _as_eastern(now)
    if bar_et.date() < now_et.date():
        return True
    if bar_et.date() > now_et.date():
        return False
    return now_et.time() >= MARKET_CLOSE


def _bars_from_history(frame, symbol: str):
    """Read ``(timestamp, close)`` pairs from ``Ticker.history`` output.

    Accepts a DataFrame with a Close column or a list of pairs / dicts, so
    tests can skip the network. A last price is not a substitute for Close.
    """
    if frame is None:
        return []
    if isinstance(frame, list | tuple):
        bars = []
        for item in frame:
            if isinstance(item, dict):
                stamp = item.get("time", item.get("date"))
                raw = item.get("close", item.get("Close"))
            else:
                try:
                    stamp, raw = item
                except (TypeError, ValueError) as exc:
                    raise QuoteError(f"No closing quote for {symbol}: unreadable history") from exc
            bars.append((stamp, raw))
        return bars
    columns = getattr(frame, "columns", None)
    if columns is None:
        raise QuoteError(f"No closing quote for {symbol}: history has no Close column")
    try:
        names = list(columns)
    except TypeError as exc:
        raise QuoteError(f"No closing quote for {symbol}: history has no Close column") from exc
    if "Close" not in names:
        raise QuoteError(f"No closing quote for {symbol}: history has no Close column")
    series = frame["Close"]
    if getattr(series, "columns", None) is not None:
        raise QuoteError(f"No closing quote for {symbol}: history returned more than one Close column")
    try:
        index = getattr(series, "index", None)
        if index is not None and hasattr(series, "tolist"):
            pairs = list(zip(list(index), series.tolist()))
        else:
            pairs = list(series.items())
    except Exception as exc:
        raise QuoteError(f"No closing quote for {symbol}: history Close could not be read") from exc
    return pairs


def _history_frame(ticker, symbol: str):
    history = getattr(ticker, "history", None)
    if not callable(history):
        raise QuoteError(f"No closing quote for {symbol}: ticker has no daily history")
    try:
        try:
            return history(period=_CLOSE_PERIOD, interval="1d", auto_adjust=False, actions=False)
        except TypeError:
            return history()
    except QuoteError:
        raise
    except Exception as exc:
        raise QuoteError(f"No closing quote for {symbol}: {exc}") from exc


def _latest_completed_close(bars, now: datetime, symbol: str):
    completed = []
    now_et = _as_eastern(now)
    for stamp, raw in bars:
        bar_time = _parse_bar_time(stamp)
        price = _as_price(raw, symbol)
        if bar_time is None or price is None:
            continue
        if bar_time > now_et:
            continue
        if not _session_complete(bar_time, now_et):
            continue
        completed.append((bar_time, price))
    if not completed:
        return None
    completed.sort(key=lambda item: item[0])
    return completed[-1]


def fetch_closing_quote(symbol: str, ticker_factory=None, now=None) -> dict:
    """Return the latest completed daily close, plus its source and time.

    ``ticker_factory`` defaults to ``yfinance.Ticker`` and exists so tests can
    supply a fake without touching the network. The price is the Yahoo daily
    ``Close`` of the last finished US session (``auto_adjust`` off, so it is
    the session close and not a split-adjusted series).

    This does not read ``fast_info``, ``last_price``, ``currentPrice``,
    ``regularMarketPrice``, or ``previousClose``. A missing close is a
    ``QuoteError``. No price is invented.
    """
    cleaned = normalize_symbol(symbol)
    factory = yf.Ticker if ticker_factory is None else ticker_factory
    moment = _as_eastern(now) if now is not None else datetime.now(EASTERN)
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            ticker = factory(cleaned)
        except QuoteError:
            raise
        except Exception as exc:
            raise QuoteError(f"Failed to fetch {cleaned}: {exc}") from exc
        frame = _history_frame(ticker, cleaned)
        bars = _bars_from_history(frame, cleaned)
    chosen = _latest_completed_close(bars, moment, cleaned)
    if chosen is None:
        raise QuoteError(f"No closing quote for {cleaned}")
    bar_time, price = chosen
    return {
        "symbol": cleaned,
        "close": price,
        "source": CLOSE_SOURCE,
        "time": bar_time,
    }
