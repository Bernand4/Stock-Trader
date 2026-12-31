from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from quotes import (
    CLOSE_SOURCE,
    DIVIDEND_HISTORY_SOURCE,
    QuoteError,
    fetch_annual_dividend,
    fetch_closing_quote,
    fetch_last_price,
    fetch_marked_quote,
    normalize_symbol,
)

ET = ZoneInfo("America/New_York")


class _Ticker:
    def __init__(self, fast=None, info=None, fast_error=False):
        self._fast = fast
        self._info = info
        self._fast_error = fast_error

    @property
    def fast_info(self):
        if self._fast_error:
            raise RuntimeError("fast info down")
        return self._fast

    @property
    def info(self):
        if self._info is None:
            raise RuntimeError("info down")
        return self._info


def _factory(ticker):
    return lambda symbol: ticker


def test_normalize_symbol():
    assert normalize_symbol(" schd ") == "SCHD"
    assert normalize_symbol("brk.b") == "BRK.B"
    with pytest.raises(QuoteError):
        normalize_symbol("")
    with pytest.raises(QuoteError):
        normalize_symbol("BAD SYMBOL")
    with pytest.raises(QuoteError):
        normalize_symbol(12)


def test_fast_info_price_is_rounded():
    ticker = _Ticker(fast={"last_price": 10.126})
    assert fetch_last_price("schd", _factory(ticker)) == 10.13


def test_subpenny_price_that_rounds_to_zero_is_rejected():
    ticker = _Ticker(fast={"last_price": 0.0002}, info={})
    with pytest.raises(QuoteError, match="Yahoo returned"):
        fetch_last_price("EXAM2", _factory(ticker))


def test_info_is_used_when_fast_price_is_missing():
    ticker = _Ticker(fast={}, info={"regularMarketPrice": 8})
    assert fetch_last_price("VZ", _factory(ticker)) == 8.0


def test_previous_close_is_not_treated_as_a_live_price():
    ticker = _Ticker(fast={"last_price": None}, info={"previousClose": 4.2})
    with pytest.raises(QuoteError, match="Yahoo returned"):
        fetch_last_price("XOM", _factory(ticker))


def test_nan_fast_price_falls_through():
    ticker = _Ticker(fast={"last_price": float("nan")}, info={"currentPrice": 15})
    assert fetch_last_price("NVDA", _factory(ticker)) == 15.0


def test_no_price_raises():
    ticker = _Ticker(fast={"last_price": 0}, info={})
    with pytest.raises(QuoteError, match="Yahoo returned no data for CIFR"):
        fetch_last_price("CIFR", _factory(ticker))


def test_missing_symbol_names_yahoo_no_data():
    ticker = _Ticker(fast={"lastPrice": None}, info={"trailingPegRatio": 1})
    ticker.history = lambda *args, **kwargs: []
    with pytest.raises(QuoteError, match="Yahoo returned no data for CBAS: symbol not found"):
        fetch_last_price("CBAS", _factory(ticker))


def test_provider_chatter_stays_off_the_console(capsys):
    def noisy(symbol):
        print("HTTP Error 404: leaked")
        raise TimeoutError("down")

    with pytest.raises(QuoteError):
        fetch_last_price("CBAS", noisy)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "leaked" not in captured.err


def test_factory_failure_raises_quote_error():
    def broken(symbol):
        raise TimeoutError("network down")

    with pytest.raises(QuoteError, match="Failed to fetch"):
        fetch_last_price("SCHD", broken)


class _HistoryTicker:
    """Daily bars only. Touching a last price or info quote is a test failure."""

    def __init__(self, bars, seen=None):
        self._bars = bars
        self.seen = seen

    @property
    def fast_info(self):
        raise AssertionError("closing quote must not read last price")

    @property
    def info(self):
        raise AssertionError("closing quote must not read info prices")

    def history(self, *args, **kwargs):
        if self.seen is not None:
            self.seen.append(kwargs)
        return self._bars


def _history_factory(ticker):
    return lambda symbol: ticker


def _bar(year, month, day, hour=0, price=10.0, tz=ET):
    return (datetime(year, month, day, hour, tzinfo=tz), price)


def test_closing_quote_returns_close_source_and_bar_time():
    seen = []
    ticker = _HistoryTicker([_bar(2026, 11, 26, price=10.126)], seen)
    quote = fetch_closing_quote(
        " schd ",
        _history_factory(ticker),
        now=datetime(2026, 11, 27, 16, 44, tzinfo=ET),
    )
    assert quote["symbol"] == "SCHD"
    assert quote["close"] == 10.13
    assert quote["source"] == CLOSE_SOURCE
    assert quote["time"] == datetime(2026, 11, 26, 0, 0, tzinfo=ET)
    assert seen[0]["interval"] == "1d"
    assert seen[0]["auto_adjust"] is False


def test_closing_quote_ignores_last_price_and_previous_close():
    ticker = _HistoryTicker([_bar(2026, 11, 26, price=10.0)])
    quote = fetch_closing_quote("AAA", _history_factory(ticker), now=datetime(2026, 11, 27, 17, 0, tzinfo=ET))
    assert quote["close"] == 10.0
    assert quote["source"] == "yfinance history Close"


def test_empty_history_is_not_filled_from_last_or_previous_close():
    ticker = _HistoryTicker([])
    with pytest.raises(QuoteError, match="No closing quote"):
        fetch_closing_quote("AAA", _history_factory(ticker), now=datetime(2026, 11, 27, 17, 0, tzinfo=ET))


def test_same_day_bar_before_the_close_is_not_a_close():
    bars = [
        _bar(2026, 11, 26, price=10.0),
        _bar(2026, 11, 27, price=99.0),
    ]
    ticker = _HistoryTicker(bars)
    before = fetch_closing_quote("AAA", _history_factory(ticker), now=datetime(2026, 11, 27, 15, 59, tzinfo=ET))
    after = fetch_closing_quote("AAA", _history_factory(ticker), now=datetime(2026, 11, 27, 16, 0, tzinfo=ET))
    assert before["close"] == 10.0
    assert before["time"].hour == 0
    assert after["close"] == 99.0


def test_only_an_unfinished_session_raises():
    ticker = _HistoryTicker([_bar(2026, 11, 27, price=99.0)])
    with pytest.raises(QuoteError, match="No closing quote"):
        fetch_closing_quote("AAA", _history_factory(ticker), now=datetime(2026, 11, 27, 15, 0, tzinfo=ET))


def test_nan_zero_and_future_bars_are_skipped():
    utc = ZoneInfo("UTC")
    bars = [
        _bar(2026, 11, 25, price=8.0),
        _bar(2026, 11, 26, price=float("nan")),
        _bar(2026, 11, 26, hour=12, price=0),
        (datetime(2026, 11, 27, 3, 0, tzinfo=utc), 11.5),
        _bar(2026, 11, 28, price=50.0),
    ]
    ticker = _HistoryTicker(bars)
    quote = fetch_closing_quote("AAA", _history_factory(ticker), now=datetime(2026, 11, 27, 18, 0, tzinfo=ET))
    assert quote["close"] == 11.5
    assert quote["time"] == datetime(2026, 11, 26, 22, 0, tzinfo=ET)


def test_dataframe_close_column_is_read_without_a_last_price():
    pandas = pytest.importorskip("pandas")
    index = pandas.to_datetime(["2026-11-26", "2026-11-27"]).tz_localize(ET)
    frame = pandas.DataFrame({"Close": [4.2, 99.0], "Open": [4.0, 4.2]}, index=index)
    ticker = _HistoryTicker(frame)
    quote = fetch_closing_quote("AAA", _history_factory(ticker), now=datetime(2026, 11, 28, 9, 0, tzinfo=ET))
    assert quote["close"] == 99.0
    assert quote["source"] == CLOSE_SOURCE


def test_history_without_a_close_column_raises():
    class _Frame:
        columns = ["Open"]

        def __getitem__(self, key):
            raise AssertionError(key)

    ticker = _HistoryTicker(_Frame())
    with pytest.raises(QuoteError, match="no Close column"):
        fetch_closing_quote("AAA", _history_factory(ticker), now=datetime(2026, 11, 27, 17, 0, tzinfo=ET))


def test_old_bar_does_not_need_an_injected_clock():
    ticker = _HistoryTicker([_bar(2020, 1, 2, price=15.5)])
    quote = fetch_closing_quote("BRK.B", _history_factory(ticker))
    assert quote["close"] == 15.5
    assert quote["symbol"] == "BRK.B"


def test_closing_quote_swallows_provider_chatter(capsys):
    class _Noisy:
        def history(self, *args, **kwargs):
            print("HTTP Error 404: leaked")
            raise TimeoutError("down")

    with pytest.raises(QuoteError, match="No closing quote"):
        fetch_closing_quote("CBAS", lambda symbol: _Noisy())
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "leaked" not in captured.err


def test_closing_factory_failure_raises_quote_error():
    def broken(symbol):
        raise TimeoutError("network down")

    with pytest.raises(QuoteError, match="Failed to fetch"):
        fetch_closing_quote("SCHD", broken)


class _LiveOrCloseTicker:
    def __init__(self, last=None, info=None, bars=None):
        self._fast = {"last_price": last}
        self._info = info if info is not None else {}
        self._bars = bars or []

    @property
    def fast_info(self):
        return self._fast

    @property
    def info(self):
        return self._info

    def history(self, *args, **kwargs):
        return self._bars


def test_marked_quote_falls_back_to_a_labeled_close():
    ticker = _LiveOrCloseTicker(last=None, info={}, bars=[_bar(2026, 12, 29, price=11.5)])
    quote = fetch_marked_quote(
        "ABC",
        _factory(ticker),
        now=datetime(2026, 12, 30, 18, 27, tzinfo=ET),
    )
    assert quote["kind"] == "close"
    assert quote["price"] == 11.5
    assert quote["source"] == CLOSE_SOURCE
    assert quote["kind"] != "live"


def test_marked_quote_keeps_a_live_last_price():
    ticker = _LiveOrCloseTicker(last=10.126, info={"previousClose": 9})
    quote = fetch_marked_quote("ABC", _factory(ticker))
    assert quote["kind"] == "live"
    assert quote["price"] == 10.13


def test_annual_dividend_falls_back_to_info_when_history_is_unavailable():
    ticker = _Ticker(fast={}, info={"dividendRate": 1.25})
    quote = fetch_annual_dividend("EXAMP", _factory(ticker))
    assert quote["annual_div"] == 1.25
    assert quote["source"] == "yfinance dividendRate"


def test_missing_dividend_is_not_invented():
    ticker = _Ticker(fast={}, info={"shortName": "Example"})
    with pytest.raises(QuoteError, match="no dividend"):
        fetch_annual_dividend("DEMO", _factory(ticker))


class _DividendTicker:
    def __init__(self, info=None, dividends=None, dividends_error=False):
        self._info = info if info is not None else {}
        self._dividends = dividends
        self._dividends_error = dividends_error

    @property
    def info(self):
        return self._info

    @property
    def dividends(self):
        if self._dividends_error:
            raise RuntimeError("dividends down")
        return self._dividends


def test_schd_like_zero_info_uses_trailing_dividend_history():
    now = datetime(2026, 12, 30, 19, 22, tzinfo=ET)
    payments = [
        (datetime(2025, 12, 10, 9, 30, tzinfo=ET), 0.278),
        (datetime(2026, 3, 25, 9, 30, tzinfo=ET), 0.257),
        (datetime(2026, 6, 24, 9, 30, tzinfo=ET), 0.253),
        (datetime(2026, 9, 23, 9, 30, tzinfo=ET), 0.267),
        (datetime(2026, 12, 9, 9, 30, tzinfo=ET), 0.280),
    ]
    ticker = _DividendTicker(
        info={"dividendRate": None, "trailingAnnualDividendRate": 0.0, "dividendYield": 2.98},
        dividends=payments,
    )
    quote = fetch_annual_dividend("SCHD", _factory(ticker), now=now)
    assert quote["annual_div"] == 1.057
    assert quote["source"] == DIVIDEND_HISTORY_SOURCE
    assert quote["source"] == "yfinance dividends, trailing 12 months"


def test_true_non_payer_with_empty_history_is_zero():
    ticker = _DividendTicker(
        info={"trailingAnnualDividendRate": 0.0, "dividendYield": 0.0},
        dividends=[],
    )
    quote = fetch_annual_dividend("CELH", _factory(ticker), now=datetime(2026, 12, 30, tzinfo=ET))
    assert quote["annual_div"] == 0.0
    assert quote["source"] == DIVIDEND_HISTORY_SOURCE


def test_info_zero_is_not_trusted_when_history_is_unavailable():
    ticker = _DividendTicker(
        info={"trailingAnnualDividendRate": 0.0},
        dividends_error=True,
    )
    with pytest.raises(QuoteError, match="no dividend"):
        fetch_annual_dividend("SCHD", _factory(ticker))


def test_history_outside_the_trailing_year_is_not_counted():
    now = datetime(2026, 12, 30, 19, 22, tzinfo=ET)
    ticker = _DividendTicker(
        info={"trailingAnnualDividendRate": 0.0},
        dividends=[(datetime(2025, 12, 10, 9, 30, tzinfo=ET), 0.278)],
    )
    quote = fetch_annual_dividend("SCHD", _factory(ticker), now=now)
    assert quote["annual_div"] == 0.0
    assert quote["source"] == DIVIDEND_HISTORY_SOURCE
