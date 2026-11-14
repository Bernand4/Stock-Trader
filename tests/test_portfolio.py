import pytest

from portfolio import (
    ACCOUNTS,
    brokerage,
    combine_holdings,
    percent_change,
    portfolio,
    render_book,
    roth_ira,
)


def test_combined_book_keeps_both_accounts():
    assert set(portfolio) == set(roth_ira) | set(brokerage)
    assert portfolio["SCHD"]["shares"] == 186.14
    assert portfolio["SCHD"]["buy_price"] == 27.08
    assert portfolio["XOM"]["shares"] == 28.6
    assert portfolio["VZ"]["accounts"] == ["Roth IRA"]
    assert portfolio["WDC"]["accounts"] == ["Individual TOD Brokerage"]


def test_merge_weights_cost_and_dividend_by_shares():
    accounts = {
        "Roth IRA": {"SCHD": {"shares": 100, "buy_price": 20, "annual_div": 1}},
        "Brokerage": {"SCHD": {"shares": 300, "buy_price": 40, "annual_div": 2}},
    }
    merged = combine_holdings(accounts)["SCHD"]
    assert merged["shares"] == 400
    assert merged["buy_price"] == 35
    assert merged["annual_div"] == 1.75
    assert merged["accounts"] == ["Roth IRA", "Brokerage"]


def test_unmerged_values_keep_their_original_types():
    assert portfolio["VZ"]["shares"] == 100
    assert isinstance(portfolio["VZ"]["shares"], int)


def test_missing_field_is_rejected():
    accounts = {"Roth IRA": {"ABC": {"shares": 1, "buy_price": 1}}}
    with pytest.raises(KeyError):
        combine_holdings(accounts)


def test_percent_change_rounds_to_cents():
    assert percent_change(30, 27.08) == 10.78
    assert percent_change(10, 10) == 0
    assert percent_change(9, 10) == -10


def test_percent_change_rejects_bad_cost():
    with pytest.raises(ValueError):
        percent_change(10, 0)
    with pytest.raises(ValueError):
        percent_change(10, -1)
    with pytest.raises(ValueError):
        percent_change("nope", 10)


def test_render_book_lists_both_accounts():
    text = render_book(ACCOUNTS)
    assert "Roth IRA" in text
    assert "Individual TOD Brokerage" in text
    assert "SCHD" in text
    assert "WDC" in text
    assert "Monthly dividend goal: $25.00" in text
