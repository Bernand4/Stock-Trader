from screener import covered_call_for, main, render_screener, screen_holdings


def test_one_hundred_shares_is_one_contract():
    row = covered_call_for("VZ", 100, 50)
    assert row["eligible"] is True
    assert row["contracts"] == 1
    assert row["suggested_strike"] == 55.0
    assert row["est_premium"] == 1.0
    assert row["est_income"] == 100.0


def test_premium_is_rounded_per_share_before_the_contract_multiply():
    row = covered_call_for("ABC", 100, 10.03)
    assert row["est_premium"] == 0.2
    assert row["est_income"] == 20.0


def test_two_contracts_and_a_shortfall():
    rich = covered_call_for("SCHD", 250, 30)
    short = covered_call_for("WDC", 4, 400)
    assert rich["contracts"] == 2
    assert rich["est_income"] == 120.0
    assert short["eligible"] is False
    assert short["shares_needed"] == 96
    assert "call" not in short or "est_income" not in short


def test_screen_splits_errors_from_ineligible_names():
    holdings = {
        "VZ": {"shares": 100},
        "WDC": {"shares": 4},
        "CBAS": {"shares": 5},
    }
    result = screen_holdings(holdings, {"VZ": 40, "WDC": 10, "CBAS": None})
    assert [row["symbol"] for row in result["eligible"]] == ["VZ"]
    assert [row["symbol"] for row in result["ineligible"]] == ["WDC"]
    assert result["errors"] == [{"symbol": "CBAS", "error": "no price"}]
    text = render_screener(result)
    assert "need 96 more shares" in text
    assert "Eligible: VZ" in text
    assert "Errors: CBAS" in text


def test_main_does_not_fetch_when_prices_are_supplied(capsys):
    holdings = {"AAA": {"shares": 50}}
    code = main(holdings, {"AAA": 10}, fetcher=lambda symbol: (_ for _ in ()).throw(AssertionError("network")))
    assert code == 0
    assert "Not eligible" in capsys.readouterr().out
