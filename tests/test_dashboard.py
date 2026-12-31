from datetime import datetime
from zoneinfo import ZoneInfo

from quotes import QuoteError

from dashboard import (
    build_report,
    format_run_time,
    goal_percent,
    main,
    position_snapshot,
    progress_bar,
    render_dashboard,
)

ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")


def _prices_at_cost(accounts):
    prices = {}
    for holdings in accounts.values():
        for symbol, data in holdings.items():
            prices[symbol] = data["buy_price"]
    return prices


def test_position_matches_the_dashboard_formulas():
    snap = position_snapshot(
        "EXAMP",
        {"shares": 100, "buy_price": 10, "annual_div": 1.2},
        12,
    )
    assert snap["position_value"] == 1200
    assert snap["gain_loss"] == 200
    assert snap["percent_change"] == 20
    assert snap["annual_income"] == 120
    assert snap["band"] == "gainer"
    assert snap["call"]["contracts"] == 1
    assert snap["call"]["suggested_strike"] == 13.2
    assert snap["call"]["est_premium"] == 24.0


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


def test_example_book_valued_at_cost_has_no_gain():
    accounts = {
        "Roth IRA": {"EXAMP": {"shares": 10, "buy_price": 12.34, "annual_div": 0.5}},
        "Individual TOD Brokerage": {"DEMO": {"shares": 2, "buy_price": 20, "annual_div": 0}},
    }
    report = build_report(accounts, [], _prices_at_cost(accounts), now="now")
    assert report["grand"]["total_gain"] == 0
    assert {account["name"] for account in report["accounts"]} == set(accounts)


def test_render_summarizes_value_income_and_the_journal(capsys):
    accounts = {"Roth IRA": {"ABC": {"shares": 100, "buy_price": 10, "annual_div": 1}}}
    trades = [
        {"date": "2026-05-11", "type": "SELL", "stock": "ABC", "shares": 8, "price": 12, "account": "Roth IRA"}
    ]
    report = build_report(accounts, trades, {"ABC": 12}, now="Saturday November 14, 2026 - 12:00 AM")
    text = render_dashboard(report)
    insights = report["insights"]
    assert insights["total_cost"] == 1000
    assert insights["gain_pct"] == 20
    assert insights["yield_on_cost"] == 10
    assert insights["yield_on_value"] == 8.33
    assert insights["call_contracts"] == 1
    assert insights["call_income"] == 24
    assert insights["best"]["symbol"] == "ABC"
    assert insights["largest"]["weight"] == 100
    assert "BERNIE'S TRADING DASHBOARD" in text
    assert "Saturday November 14, 2026 - 12:00 AM" in text
    assert "Market value     $1,200.00" in text
    assert "Cost basis       $1,000.00" in text
    assert "Unrealized       🟢 $200.00 (+20.00%)" in text
    assert "Need $16.67 more" in text
    assert "Roth IRA 100.0%" in text
    assert "Best / worst     ABC +20.00%" in text
    assert "1 live" in text
    assert "est." not in text
    assert "   ROTH IRA" in text
    assert "ABC" in text and "100" in text and "12.00" in text
    assert "ACCOUNT SUMMARY" in text
    assert "Monthly Divs:     $8.33" in text
    assert "COVERED CALL OPPORTUNITIES" in text
    assert "ABC - 1 contract(s) | Strike ~$13.20 | Est. $24.00" in text
    assert "Big Gainers: ABC +20.00%" in text
    assert "not a live option quote" in text
    assert "GRAND TOTAL — ALL ACCOUNTS" in text
    assert "Total Portfolio Value: $1,200.00" in text
    assert "Yield on cost:         10.00%" in text
    assert "TRADE JOURNAL — ALL TRANSACTIONS" in text
    assert "2026-05-11" in text and "SELL" in text and "ABC" in text
    assert "$96.00" in text
    assert "Net Cash Flow:    🟢 $96.00" in text
    assert "Roth IRA 🟢 $96.00" in text
    assert "Always Moving Forward" in text

    assert main(accounts, trades, {"ABC": 12}, now="now") == 0
    assert "GRAND TOTAL" in capsys.readouterr().out


def test_progress_bar_fills_and_caps():
    assert progress_bar(0, 25) == "░" * 20
    assert progress_bar(12.5, 25) == "█" * 10 + "░" * 10
    assert progress_bar(25, 25) == "█" * 20
    assert progress_bar(50, 25) == "█" * 20
    assert goal_percent(8.33, 25) == 33.3


def test_partial_quote_failure_keeps_the_other_position(capsys):
    def fetcher(symbol):
        if symbol == "BBB":
            raise QuoteError("timeout talking to Yahoo")
        return 12

    accounts = {
        "Roth IRA": {
            "AAA": {"shares": 10, "buy_price": 10, "annual_div": 0},
            "BBB": {"shares": 5, "buy_price": 8, "annual_div": 0},
        }
    }
    assert main(accounts, [], fetcher=fetcher, now="now") == 0
    output = capsys.readouterr().out
    assert "timeout talking to Yahoo" in output
    assert "Quotes failed for BBB" in output
    assert "est." in output
    assert "live" in output
    assert "Market value     $160.00" in output


def test_bad_holding_is_skipped_and_left_out_of_the_total():
    accounts = {
        "Roth IRA": {
            "AAA": {"shares": 10, "buy_price": 10, "annual_div": 0},
            "BAD": {"shares": -1, "buy_price": 10, "annual_div": 0},
        }
    }
    report = build_report(accounts, [], {"AAA": 12, "BAD": 12}, now="now")
    account = report["accounts"][0]
    assert account["total_value"] == 120
    assert account["errors"][0]["symbol"] == "BAD"
    text = render_dashboard(report)
    assert "Skipped BAD:" in text
    assert "non-negative" in text


def test_bad_trade_does_not_drop_the_journal():
    accounts = {"Roth IRA": {"AAA": {"shares": 1, "buy_price": 10, "annual_div": 0}}}
    trades = [
        {"date": "2026-01-01", "type": "BUY", "stock": "AAA", "shares": 1, "price": 5, "account": "Roth IRA"},
        {"date": "bad", "type": "BUY", "stock": "AAA", "shares": 1},
    ]
    report = build_report(accounts, trades, {"AAA": 10}, now="now")
    assert report["journal"]["net"] == -5
    assert report["journal"]["errors"][0]["index"] == 2
    text = render_dashboard(report)
    assert "Skipped trade 2:" in text
    assert "2026-01-01" in text


def test_best_worst_and_weights():
    accounts = {
        "Roth IRA": {
            "AAA": {"shares": 10, "buy_price": 10, "annual_div": 0},
            "BBB": {"shares": 10, "buy_price": 10, "annual_div": 0},
        }
    }
    report = build_report(accounts, [], {"AAA": 12, "BBB": 8}, now="now")
    insights = report["insights"]
    assert insights["best"]["symbol"] == "AAA"
    assert insights["worst"]["symbol"] == "BBB"
    assert insights["largest"]["symbol"] == "AAA"
    assert insights["best"]["weight"] == 60
    assert insights["worst"]["weight"] == 40
    assert "Watch List:  BBB -20.00%" in render_dashboard(report)


def test_example_book_report_names_both_accounts_and_the_goal():
    accounts = {
        "Roth IRA": {"EXAMP": {"shares": 100, "buy_price": 10, "annual_div": 3.6}},
        "Individual TOD Brokerage": {"DEMO": {"shares": 10, "buy_price": 20, "annual_div": 0}},
    }
    report = build_report(accounts, [], _prices_at_cost(accounts), now="now")
    text = render_dashboard(report)
    assert "Roth IRA" in text
    assert "Individual TOD Brokerage" in text
    assert "ACHIEVED" in text
    assert "$30.00" in text
    assert "EXAMP" in text
    assert "est." not in text
    assert round(sum(row["weight"] for row in report["insights"]["accounts"]), 1) == 100.0
    assert round(sum(row["weight"] for row in report["insights"]["positions"]), 1) == 100.0


def test_header_uses_eastern_time_with_et_label():
    winter = datetime(2026, 12, 31, 0, 27, tzinfo=UTC)
    summer = datetime(2026, 7, 1, 22, 27, tzinfo=UTC)
    assert format_run_time(winter) == "Wednesday December 30, 2026 - 07:27 PM ET"
    assert format_run_time(summer) == "Wednesday July 01, 2026 - 06:27 PM ET"


def test_main_header_uses_injected_clock(capsys):
    accounts = {"Roth IRA": {"ABC": {"shares": 1, "buy_price": 10, "annual_div": 0}}}
    clock = lambda: datetime(2026, 12, 31, 0, 27, tzinfo=UTC)
    assert main(accounts, [], {"ABC": 10}, clock=clock) == 0
    output = capsys.readouterr().out
    assert "Wednesday December 30, 2026 - 07:27 PM ET" in output
    assert "December 31, 2026 - 12:27 AM" not in output


def test_failed_quote_shows_yahoo_reason_and_stays_at_cost(capsys):
    def fetcher(symbol):
        raise QuoteError("Yahoo returned no data for CBAS: symbol not found")

    accounts = {"Brokerage": {"CBAS": {"shares": 5, "buy_price": 10, "annual_div": 0}}}
    assert main(accounts, [], fetcher=fetcher, now="now") == 0
    output = capsys.readouterr().out
    assert "Yahoo returned no data for CBAS: symbol not found" in output
    assert "est." in output
    assert "10.00" in output


def test_close_fallback_is_labeled_and_not_called_live(capsys):
    stamp = datetime(2026, 12, 29, 0, 0, tzinfo=ET)

    def fetcher(symbol):
        return {
            "price": 11.5,
            "kind": "close",
            "source": "yfinance history Close",
            "time": stamp,
        }

    accounts = {"Roth IRA": {"ABC": {"shares": 2, "buy_price": 10, "annual_div": 0}}}
    assert main(accounts, [], fetcher=fetcher, now="now") == 0
    output = capsys.readouterr().out
    assert "close" in output
    assert "not a live price" in output
    assert "11.50" in output
    assert "1 live" not in output


def test_null_cost_shows_unknown_gain():
    snap = position_snapshot("DEMO", {"shares": 2, "buy_price": None, "annual_div": None}, 20)
    assert snap["gain_loss"] is None
    assert snap["percent_change"] is None
    assert snap["cost_basis"] is None
    assert snap["annual_income"] is None
    report = build_report(
        {"Roth IRA": {"DEMO": {"shares": 2, "buy_price": None, "annual_div": 0}}},
        [],
        {"DEMO": 20},
        now="now",
    )
    text = render_dashboard(report)
    assert "unknown" in text


def test_small_moves_are_not_watch_list_items():
    snap = position_snapshot("ABC", {"shares": 1, "buy_price": 100, "annual_div": 0}, 100)
    assert snap["band"] == "steady"
    snap = position_snapshot("ABC", {"shares": 1, "buy_price": 100, "annual_div": 0}, 94)
    assert snap["percent_change"] == -6
    assert snap["band"] == "watch"
