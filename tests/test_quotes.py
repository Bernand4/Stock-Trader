import pytest

from quotes import QuoteError, fetch_last_price, normalize_symbol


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


def test_info_is_used_when_fast_price_is_missing():
    ticker = _Ticker(fast={}, info={"regularMarketPrice": 8})
    assert fetch_last_price("VZ", _factory(ticker)) == 8.0


def test_previous_close_is_the_last_resort():
    ticker = _Ticker(fast={"last_price": None}, info={"previousClose": 4.2})
    assert fetch_last_price("XOM", _factory(ticker)) == 4.2


def test_nan_fast_price_falls_through():
    ticker = _Ticker(fast={"last_price": float("nan")}, info={"currentPrice": 15})
    assert fetch_last_price("NVDA", _factory(ticker)) == 15.0


def test_no_price_raises():
    ticker = _Ticker(fast={"last_price": 0}, info={})
    with pytest.raises(QuoteError, match="No price"):
        fetch_last_price("CIFR", _factory(ticker))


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
