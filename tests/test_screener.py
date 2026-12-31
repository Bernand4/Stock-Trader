import pytest

from screener import CriteriaError, covered_call_for, main, render_screener, resolve_criteria, screen_holdings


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
    rich = covered_call_for("EXAMP", 250, 30)
    short = covered_call_for("DEMO", 4, 400)
    assert rich["contracts"] == 2
    assert rich["est_income"] == 120.0
    assert short["eligible"] is False
    assert short["shares_needed"] == 96
    assert "call" not in short or "est_income" not in short


def test_screen_splits_errors_from_ineligible_names():
    holdings = {
        "EXAMP": {"shares": 100},
        "DEMO": {"shares": 4},
        "MISS": {"shares": 5},
    }
    result = screen_holdings(holdings, {"EXAMP": 40, "DEMO": 10, "MISS": None})
    assert [row["symbol"] for row in result["eligible"]] == ["EXAMP"]
    assert [row["symbol"] for row in result["ineligible"]] == ["DEMO"]
    assert result["errors"] == [{"symbol": "MISS", "error": "no price"}]
    text = render_screener(result)
    assert "need 96 more shares" in text
    assert "Eligible: EXAMP" in text
    assert "Errors: MISS" in text


def test_overrides_and_environment_change_who_passes():
    holdings = {
        "AAA": {"shares": 60, "annual_div": 0.5},
        "BBB": {"shares": 60, "annual_div": 2},
    }
    prices = {"AAA": 4, "BBB": 12}
    loose = screen_holdings(holdings, prices, min_shares=50)
    assert [row["symbol"] for row in loose["eligible"]] == ["AAA", "BBB"]

    strict = screen_holdings(
        holdings,
        prices,
        min_shares=50,
        min_price=5,
        min_annual_dividend=1,
    )
    assert [row["symbol"] for row in strict["eligible"]] == ["BBB"]
    reasons = strict["ineligible"][0]["reasons"]
    assert any("below $5.00" in reason for reason in reasons)
    assert any("dividend" in reason for reason in reasons)
    assert "min price $5" in render_screener(strict)

    from_env = screen_holdings(holdings, prices, environ={"SCREEN_MIN_SHARES": "50", "SCREEN_MIN_PRICE": ""})
    assert [row["symbol"] for row in from_env["eligible"]] == ["AAA", "BBB"]
    forced = screen_holdings(holdings, prices, environ={"SCREEN_MIN_SHARES": "50"}, min_shares=100)
    assert forced["eligible"] == []
    assert forced["criteria"]["min_shares"] == 100


def test_invalid_criteria_and_duplicate_symbols():
    with pytest.raises(CriteriaError, match="positive"):
        screen_holdings({"AAA": {"shares": 1}}, {"AAA": 1}, min_shares=0)
    with pytest.raises(CriteriaError, match="unknown"):
        screen_holdings({"AAA": {"shares": 1}}, {"AAA": 1}, side="left")
    with pytest.raises(CriteriaError, match="between 0 and 1"):
        resolve_criteria(environ={"SCREEN_PREMIUM_RATE": "2"})

    result = screen_holdings(
        [
            {"symbol": "vz", "shares": 100, "annual_div": 1},
            {"symbol": "VZ", "shares": 10, "annual_div": 1},
            {"symbol": "BAD NAME", "shares": 100},
            {"symbol": "NEG", "shares": -5},
        ],
        {"VZ": 40, "NEG": 10},
    )
    assert [row["symbol"] for row in result["eligible"]] == ["VZ"]
    assert [error["error"] for error in result["errors"]] == [
        "duplicate symbol",
        "Invalid symbol: 'BAD NAME'",
        "shares must be non-negative",
    ]


def test_cli_applies_rules_and_rejects_bad_flags(capsys):
    holdings = {"AAA": {"shares": 40, "annual_div": 1}}
    code = main(holdings, {"AAA": 10}, argv=["--min-shares", "40", "--strike-buffer", "1.05"])
    assert code == 0
    output = capsys.readouterr().out
    assert "Eligible: AAA" in output
    assert "min shares 40" in output

    assert main(holdings, {"AAA": 10}, argv=["--min-shares", "0"]) == 2
    assert main(holdings, {"AAA": 10}, argv=["--premium-rate", "lots"]) == 2


def test_main_does_not_fetch_when_prices_are_supplied(capsys):
    holdings = {"AAA": {"shares": 50}}
    code = main(holdings, {"AAA": 10}, fetcher=lambda symbol: (_ for _ in ()).throw(AssertionError("network")))
    assert code == 0
    assert "Not eligible" in capsys.readouterr().out
