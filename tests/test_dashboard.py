from dashboard import (
    JOURNAL_NOTE,
    build_report,
    main,
    position_snapshot,
    render_dashboard,
)


def _prices_at_cost(accounts):
    prices = {}
    for holdings in accounts.values():
        for symbol, data in holdings.items():
            prices[symbol] = data["buy_price"]
    return prices


def test_position_matches_the_dashboard_formulas():
    snap = position_snapshot(
        "SCHD",
        {"shares": 186.14, "buy_price": 27.08, "annual_div": 1.12},
        30,
    )
    assert snap["position_value"] == 5584.2
    assert snap["gain_loss"] == 543.53
    assert snap["percent_change"] == 10.78
    assert snap["annual_income"] == 208.48
    assert snap["band"] == "gainer"
    assert snap["call"]["contracts"] == 1
    assert snap["call"]["suggested_strike"] == 33.0
    assert snap["call"]["est_premium"] == 60.0


def test_dashboard_premium_is_rounded_on_the_contract_not_per_share():
    snap = position_snapshot("ABC", {"shares": 100, "buy_price": 10, "annual_div": 0}, 10.03)
    assert snap["call"]["est_premium"] == 20.06


def test_failed_quote_falls_back_to_cost_and_is_flagged():
    account_book = {"Roth IRA": {"ABC": {"shares": 100, "buy_price": 10, "annual_div": 1}}}
    report = build_report(account_book, [], {"ABC": None}, now="Monday January 01, 2026 - 09:00 AM")
    position = report["accounts"][0]["positions"][0]
    assert position["estimated"] is True
    assert position["current_price"] == 10
    assert position["gain_loss"] == 0


def test_grand_monthly_uses_annual_income_not_the_sum_of_rounded_months():
    accounts = {
        "Roth IRA": {"AAA": {"shares": 1, "buy_price": 10, "annual_div": 10}},
        "Brokerage": {"BBB": {"shares": 1, "buy_price": 10, "annual_div": 10}},
    }
    report = build_report(accounts, [], {"AAA": 10, "BBB": 10}, now="now")
    assert report["accounts"][0]["monthly_divs"] == 0.83
    assert report["accounts"][1]["monthly_divs"] == 0.83
    assert report["grand"]["monthly"] == 1.67
    assert report["grand"]["goal_met"] is False
    assert report["grand"]["goal_gap"] == 23.33


def test_real_book_valued_at_cost_has_no_gain():
    from portfolio import ACCOUNTS, trades

    report = build_report(ACCOUNTS, trades, _prices_at_cost(ACCOUNTS), now="now")
    assert report["grand"]["total_gain"] == 0
    assert {account["name"] for account in report["accounts"]} == set(ACCOUNTS)


def test_render_keeps_the_legacy_sections(capsys):
    accounts = {"Roth IRA": {"ABC": {"shares": 100, "buy_price": 10, "annual_div": 1}}}
    trades = [
        {"date": "2026-05-11", "type": "SELL", "stock": "ABC", "shares": 8, "price": 12, "account": "Roth IRA"}
    ]
    report = build_report(accounts, trades, {"ABC": 12}, now="Saturday November 14, 2026 - 12:00 AM")
    text = render_dashboard(report)
    assert "BERNIE'S TRADING DASHBOARD" in text
    assert "Saturday November 14, 2026 - 12:00 AM" in text
    assert "   ROTH IRA" in text
    assert "Shares:         100" in text
    assert "Buy Price:      $10" in text
    assert "Current Price:  $12.0" in text
    assert "Position Value: $1200.0" in text
    assert "Gain/Loss:      🟢 $200.0 (20.0%)" in text
    assert "Annual Div:     $100.0" in text
    assert "ACCOUNT SUMMARY" in text
    assert "Monthly Divs:     $8.33" in text
    assert "COVERED CALL OPPORTUNITIES" in text
    assert "ABC - 1 contract(s) | Strike ~$13.2 | Est. $24.0" in text
    assert "Big Gainers: ABC +20.0%" in text
    assert "GRAND TOTAL — ALL ACCOUNTS" in text
    assert "Total Portfolio Value: $1200.0" in text
    assert "Monthly Dividends:     $8.33 ❌ Need $16.67 more" in text
    assert "TRADE JOURNAL — ALL TRANSACTIONS" in text
    assert "2026-05-11 | SELL | ABC | 8 shares | $12 | $96.0 | Roth IRA" in text
    assert "Net Cash Flow:    🟢 $96.0" in text
    assert JOURNAL_NOTE[0] in text
    assert "Always Moving Forward" in text

    assert main(accounts, trades, {"ABC": 12}, now="now") == 0
    assert "GRAND TOTAL" in capsys.readouterr().out


def test_small_moves_are_not_watch_list_items():
    snap = position_snapshot("ABC", {"shares": 1, "buy_price": 100, "annual_div": 0}, 100)
    assert snap["band"] == "steady"
    snap = position_snapshot("ABC", {"shares": 1, "buy_price": 100, "annual_div": 0}, 94)
    assert snap["percent_change"] == -6
    assert snap["band"] == "watch"
