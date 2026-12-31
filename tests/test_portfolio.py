import json

import pytest

from portfolio import (
    HoldingsError,
    combine_holdings,
    load_holdings_file,
    percent_change,
    render_book,
    reset_holdings_cache,
    validate_holdings_document,
)


def _example_accounts():
    return {
        "Roth IRA": {"EXAMP": {"shares": 10, "buy_price": 12.34, "annual_div": 0.5}},
        "Individual TOD Brokerage": {"DEMO": {"shares": 2, "buy_price": 20, "annual_div": 0}},
    }


def test_merge_weights_cost_and_dividend_by_shares():
    accounts = {
        "Roth IRA": {"EXAMP": {"shares": 100, "buy_price": 20, "annual_div": 1}},
        "Brokerage": {"EXAMP": {"shares": 300, "buy_price": 40, "annual_div": 2}},
    }
    merged = combine_holdings(accounts)["EXAMP"]
    assert merged["shares"] == 400
    assert merged["buy_price"] == 35
    assert merged["annual_div"] == 1.75
    assert merged["accounts"] == ["Roth IRA", "Brokerage"]


def test_null_cost_stays_unknown_when_accounts_are_merged():
    accounts = {
        "Roth IRA": {"EXAMP": {"shares": 1, "buy_price": None, "annual_div": 1}},
        "Brokerage": {"EXAMP": {"shares": 1, "buy_price": 10, "annual_div": 1}},
    }
    merged = combine_holdings(accounts)["EXAMP"]
    assert merged["buy_price"] is None
    assert merged["annual_div"] == 1


def test_unmerged_values_keep_their_original_types():
    accounts = {"Roth IRA": {"EXAMP": {"shares": 10, "buy_price": 12.34, "annual_div": 0.5}}}
    assert combine_holdings(accounts)["EXAMP"]["shares"] == 10
    assert isinstance(combine_holdings(accounts)["EXAMP"]["shares"], int)


def test_missing_field_is_rejected():
    accounts = {"Roth IRA": {"ABC": {"buy_price": 1}}}
    with pytest.raises(KeyError):
        combine_holdings(accounts)


def test_percent_change_rounds_to_cents():
    assert percent_change(30, 20) == 50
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
    text = render_book(_example_accounts())
    assert "Roth IRA" in text
    assert "Individual TOD Brokerage" in text
    assert "EXAMP" in text
    assert "DEMO" in text
    assert "Monthly dividend goal: $25.00" in text


def test_example_file_loads(tmp_path):
    reset_holdings_cache()
    source = __import__("pathlib").Path(__file__).resolve().parents[1] / "holdings.example.json"
    book = load_holdings_file(str(source))
    assert "EXAMP" in book["accounts"]["Roth IRA"]
    assert book["accounts"]["Individual TOD Brokerage"]["EXAM2"]["buy_price"] is None
    assert "EXAMPLE" in book["source"]


def test_malformed_file_names_the_bad_field(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"accounts": {"Roth IRA": {"EXAMP": {"shares": "nope"}}}, "as_of": "x", "source": "y"}))
    with pytest.raises(HoldingsError, match=r"accounts\.Roth IRA\.EXAMP\.shares"):
        load_holdings_file(str(path))


def test_unknown_top_level_field_is_rejected():
    with pytest.raises(HoldingsError, match="secret"):
        validate_holdings_document(
            {
                "accounts": {"Roth IRA": {}},
                "as_of": "example",
                "source": "example",
                "secret": True,
            }
        )
