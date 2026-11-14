import pytest

from quotes import QuoteError
from tracker import build_tracker, collect_prices, main, position_row, render_tracker


def test_position_math():
    row = position_row("SCHD", {"shares": 186.14, "buy_price": 27.08}, 30)
    assert row["position_value"] == 5584.2
    assert row["gain_loss"] == 543.53
    assert row["percent_change"] == 10.78


def test_totals_sum_rounded_rows():
    holdings = {
        "AAA": {"shares": 10, "buy_price": 10},
        "BBB": {"shares": 5, "buy_price": 20},
    }
    report = build_tracker(holdings, {"AAA": 12, "BBB": 10})
    assert report["rows"][0]["gain_loss"] == 20
    assert report["rows"][1]["gain_loss"] == -50
    assert report["total_value"] == 170
    assert report["total_gain_loss"] == -30


def test_zero_gain_is_green_in_the_report():
    report = build_tracker({"AAA": {"shares": 1, "buy_price": 10}}, {"AAA": 10})
    text = render_tracker(report)
    assert "🟢 $0.0" in text
    assert "TOTAL PORTFOLIO VALUE: $10.0" in text


def test_negative_shares_and_missing_price_are_rejected():
    with pytest.raises(ValueError):
        position_row("AAA", {"shares": -1, "buy_price": 10}, 10)
    with pytest.raises(KeyError):
        build_tracker({"AAA": {"shares": 1, "buy_price": 10}}, {})


def test_collect_prices_stops_when_a_quote_fails():
    def fetcher(symbol):
        if symbol == "BBB":
            raise QuoteError("down")
        return 10

    with pytest.raises(QuoteError, match="incomplete"):
        collect_prices({"AAA": {}, "BBB": {}}, fetcher)


def test_main_uses_supplied_prices_and_skips_the_network(capsys):
    holdings = {"AAA": {"shares": 2, "buy_price": 5}}
    code = main(holdings, {"AAA": 6}, fetcher=lambda symbol: (_ for _ in ()).throw(AssertionError("network")))
    assert code == 0
    output = capsys.readouterr().out
    assert "AAA" in output
    assert "TOTAL PORTFOLIO VALUE: $12.0" in output


def test_main_reports_a_quote_failure(capsys):
    def fetcher(symbol):
        raise QuoteError("nope")

    code = main({"AAA": {"shares": 1, "buy_price": 1}}, fetcher=fetcher)
    assert code == 1
    assert "nope" in capsys.readouterr().out
