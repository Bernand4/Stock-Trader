import pytest

from dividends import main, position_income, render_dividends, summarize_income


def test_paying_position_splits_the_year():
    income = position_income(186.14, 1.12)
    assert income["annual"] == 208.48
    assert income["quarterly"] == 52.12
    assert income["monthly"] == 17.37
    assert income["pays"] is True


def test_zero_dividend_is_non_paying_even_when_shares_exist():
    income = position_income(25, 0)
    assert income["pays"] is False
    assert income["annual"] == 0


def test_summary_reaches_the_goal_and_names_both_groups():
    holdings = {
        "SCHD": {"shares": 100, "buy_price": 20, "annual_div": 1.2},
        "CIFR": {"shares": 10, "buy_price": 5, "annual_div": 0},
    }
    report = summarize_income(holdings, monthly_goal=10)
    assert report["paying"] == ["SCHD"]
    assert report["non_paying"] == ["CIFR"]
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
    holdings = {"VZ": {"shares": 100, "buy_price": 47.13, "annual_div": 2.66}}
    assert main(holdings) == 0
    assert "VZ" in capsys.readouterr().out
