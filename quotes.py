"""Live quote lookup.

Prices come from Yahoo Finance through yfinance. No API key is required.
"""

from __future__ import annotations

import contextlib
import io
import math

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
