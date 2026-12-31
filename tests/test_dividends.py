import pytest

from dividends import main, position_income, render_dividends, summarize_income


def test_paying_position_splits_the_year():
    income = position_income(10, 1.2)
    assert income["annual"] == 12
    assert income["quarterly"] == 3
    assert income["monthly"] == 1
    assert income["pays"] is True


def test_zero_dividend_is_non_paying_even_when_shares_exist():
    income = position_income(25, 0)
    assert income["pays"] is False
    assert income["annual"] == 0


def test_summary_reaches_the_goal_and_names_both_groups():
    holdings = {
        "EXAMP": {"shares": 100, "buy_price": 20, "annual_div": 1.2},
        "DEMO": {"shares": 10, "buy_price": 5, "annual_div": 0},
    }
    report = summarize_income(holdings, monthly_goal=10)
    assert report["paying"] == ["EXAMP"]
    assert report["non_paying"] == ["DEMO"]
    assert report["total_annual"] == 120
    assert report["monthly"] == 10
    assert report["goal_met"] is True
    text = render_dividends(report)
    assert "No dividend paid" in text
    assert "✅ ACHIEVED!" in text


def test_goal_gap_uses_the_rounded_monthly_total():
    holdings = {
        "AAA": {"shares": 1, "buy_price": 1, "annual_div": 10},
        "BBB": {"shares": 1, "buy_price": 1, "annual_div": 10},
    }
    report = summarize_income(holdings, monthly_goal=25)
    assert report["monthly"] == 1.67
    assert report["goal_met"] is False
    assert report["gap"] == 23.33
    assert "Need $23.33 more/month" in render_dividends(report)


def test_negative_inputs_are_rejected():
    with pytest.raises(ValueError):
        position_income(-1, 1)
    with pytest.raises(ValueError):
        position_income(1, -1)
    with pytest.raises(ValueError):
        summarize_income({}, monthly_goal=-1)


def test_main_prints_without_network(capsys):
    holdings = {"EXAMP": {"shares": 10, "buy_price": 12.34, "annual_div": 0.5}}
    assert main(holdings) == 0
    assert "EXAMP" in capsys.readouterr().out


def test_null_dividend_is_looked_up_and_labeled(capsys):
    holdings = {"EXAMP": {"shares": 10, "buy_price": 12.34, "annual_div": None}}

    def fetcher(symbol):
        return {"annual_div": 0.8, "source": "yfinance dividendRate"}

    assert main(holdings, fetcher=fetcher) == 0
    output = capsys.readouterr().out
    assert "yfinance dividendRate" in output
    assert "$0.8/year" in output


def test_failed_dividend_lookup_stays_unknown(capsys):
    from quotes import QuoteError

    holdings = {"DEMO": {"shares": 2, "buy_price": 20, "annual_div": None}}

    def fetcher(symbol):
        raise QuoteError("Yahoo returned no dividend for DEMO")

    assert main(holdings, fetcher=fetcher) == 0
    output = capsys.readouterr().out
    assert "unknown" in output
    assert "dividend unknown" in output
