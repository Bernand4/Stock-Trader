"""Two-account trading dashboard.

Quotes that fail fall back to buy price, matching the previous dashboard.
The fallback is recorded on each position so a later report can label it.
Running this file prints the report. Importing it does not.
"""

from __future__ import annotations

from datetime import datetime

from portfolio import (
    ACCOUNTS,
    MIN_SHARES_FOR_CALL,
    MONTHLY_DIVIDEND_GOAL,
    percent_change,
    trades,
)
from quotes import QuoteError, fetch_last_price

UP_THRESHOLD = 10
DOWN_THRESHOLD = -5
STRIKE_BUFFER = 1.10
PREMIUM_RATE = 0.02

JOURNAL_NOTE = [
    "  📝 JOURNAL NOTE — AAOI May 11 2026",
    "  Panic sold 8 shares at $163.82 — bought at $166.80",
    "  Loss: -$23.84 — Stock has since recovered.",
    "  Lesson: Stick to the plan. No panic selling.",
]


def position_snapshot(
    symbol: str,
    data: dict,
    current_price,
    *,
    estimated: bool = False,
    min_shares: float = MIN_SHARES_FOR_CALL,
    strike_buffer: float = STRIKE_BUFFER,
    premium_rate: float = PREMIUM_RATE,
    up_threshold: float = UP_THRESHOLD,
    down_threshold: float = DOWN_THRESHOLD,
) -> dict:
    shares = float(data["shares"])
    buy = float(data["buy_price"])
    annual_div = float(data["annual_div"])
    if shares < 0:
        raise ValueError(f"{symbol} shares must be non-negative")
    if annual_div < 0:
        raise ValueError(f"{symbol} annual_div must be non-negative")
    price = round(float(current_price), 2)
    if price <= 0:
        raise ValueError(f"{symbol} price must be positive")

    value = round(shares * price, 2)
    gain = round((price - buy) * shares, 2)
    pct = percent_change(price, buy)
    annual_income = round(annual_div * shares, 2)
    call = None
    if shares >= min_shares:
        contracts = int(shares // 100)
        call = {
            "contracts": contracts,
            "suggested_strike": round(price * strike_buffer, 2),
            "est_premium": round(price * premium_rate * 100 * contracts, 2),
        }
    if pct >= up_threshold:
        band = "gainer"
    elif pct <= down_threshold:
        band = "watch"
    else:
        band = "steady"
    return {
        "symbol": symbol,
        "shares": data["shares"],
        "buy_price": data["buy_price"],
        "current_price": price,
        "estimated": estimated,
        "position_value": value,
        "cost_basis": round(shares * buy, 2),
        "gain_loss": gain,
        "percent_change": pct,
        "annual_income": annual_income,
        "call": call,
        "band": band,
    }


def build_account(name: str, holdings: dict, prices: dict) -> dict:
    positions = []
    errors = []
    for symbol, data in holdings.items():
        raw = prices.get(symbol)
        estimated = raw is None
        price = data["buy_price"] if estimated else raw
        try:
            positions.append(position_snapshot(symbol, data, price, estimated=estimated))
        except (KeyError, TypeError, ValueError) as exc:
            errors.append({"symbol": symbol, "error": str(exc)})
    total_value = round(sum(row["position_value"] for row in positions), 2)
    total_gain = round(sum(row["gain_loss"] for row in positions), 2)
    total_divs = round(sum(row["annual_income"] for row in positions), 2)
    return {
        "name": name,
        "positions": positions,
        "errors": errors,
        "total_value": total_value,
        "total_gain": total_gain,
        "total_divs": total_divs,
        "monthly_divs": round(total_divs / 12, 2),
    }


def journal_cash_flow(trade_rows) -> dict:
    """Dashboard cash flow counts buys and sells only, as the original report did."""
    bought = 0.0
    sold = 0.0
    rows = []
    for trade in trade_rows:
        total = round(float(trade["shares"]) * float(trade["price"]), 2)
        kind = trade["type"]
        rows.append({**trade, "total": total})
        if kind == "BUY":
            bought += total
        elif kind == "SELL":
            sold += total
    return {
        "rows": rows,
        "total_bought": round(bought, 2),
        "total_sold": round(sold, 2),
        "net": round(sold - bought, 2),
    }


def build_report(accounts: dict, trade_rows, prices: dict, *, now: str, monthly_goal: float = MONTHLY_DIVIDEND_GOAL) -> dict:
    built = [build_account(name, holdings, prices) for name, holdings in accounts.items()]
    annual = sum(account["total_divs"] for account in built)
    monthly = round(annual / 12, 2)
    goal = float(monthly_goal)
    return {
        "now": now,
        "accounts": built,
        "journal": journal_cash_flow(trade_rows),
        "grand": {
            "total_value": round(sum(account["total_value"] for account in built), 2),
            "total_gain": round(sum(account["total_gain"] for account in built), 2),
            "monthly": monthly,
            "goal": goal,
            "goal_met": monthly >= goal,
            "goal_gap": round(goal - monthly, 2),
        },
    }


def _call_text(position: dict) -> str:
    call = position["call"]
    return (
        f"{position['symbol']} - {call['contracts']} contract(s) | "
        f"Strike ~${call['suggested_strike']} | Est. ${call['est_premium']}"
    )


def render_account(account: dict) -> str:
    lines = ["=" * 55, "   " + account["name"].upper(), "=" * 55]
    gainers = []
    watching = []
    for position in account["positions"]:
        direction = "🟢" if position["gain_loss"] >= 0 else "🔴"
        lines.extend(
            [
                "",
                "  " + position["symbol"],
                "    Shares:         " + str(position["shares"]),
                "    Buy Price:      $" + str(position["buy_price"]),
                "    Current Price:  $" + str(position["current_price"]),
                "    Position Value: $" + str(position["position_value"]),
                "    Gain/Loss:      "
                + direction
                + " $"
                + str(position["gain_loss"])
                + " ("
                + str(position["percent_change"])
                + "%)",
            ]
        )
        if position["annual_income"] > 0:
            lines.append("    Annual Div:     $" + str(position["annual_income"]))
        lines.append("-" * 55)
        if position["band"] == "gainer":
            gainers.append(position["symbol"] + " +" + str(position["percent_change"]) + "%")
        elif position["band"] == "watch":
            watching.append(position["symbol"] + " " + str(position["percent_change"]) + "%")

    gain_direction = "🟢" if account["total_gain"] >= 0 else "🔴"
    lines.extend(
        [
            "",
            "  ACCOUNT SUMMARY",
            "  Total Value:      $" + str(account["total_value"]),
            "  Total Gain/Loss:  " + gain_direction + " $" + str(account["total_gain"]),
            "  Monthly Divs:     $" + str(account["monthly_divs"]),
        ]
    )
    calls = [_call_text(position) for position in account["positions"] if position["call"]]
    if calls:
        lines.extend(["", "  COVERED CALL OPPORTUNITIES"])
        lines.extend("  ✅ " + call for call in calls)
    if gainers:
        lines.extend(["", "  🚀 Big Gainers: " + ", ".join(gainers)])
    if watching:
        lines.extend(["", "  ⚠️  Watch List:  " + ", ".join(watching)])
    return "\n".join(lines)


def render_journal(journal: dict) -> str:
    lines = ["=" * 55, "   TRADE JOURNAL — ALL TRANSACTIONS", "=" * 55]
    for row in journal["rows"]:
        lines.append(
            "  "
            + row["date"]
            + " | "
            + row["type"]
            + " | "
            + row["stock"]
            + " | "
            + str(row["shares"])
            + " shares | $"
            + str(row["price"])
            + " | $"
            + str(row["total"])
            + " | "
            + row["account"]
        )
    direction = "🟢" if journal["net"] >= 0 else "🔴"
    lines.extend(
        [
            "",
            "  JOURNAL SUMMARY",
            "  Total Bought:     $" + str(journal["total_bought"]),
            "  Total Sold:       $" + str(journal["total_sold"]),
            "  Net Cash Flow:    " + direction + " $" + str(journal["net"]),
            "",
            *JOURNAL_NOTE,
        ]
    )
    return "\n".join(lines)


def render_dashboard(report: dict) -> str:
    chunks = [
        "\n".join(
            [
                "=" * 55,
                "      BERNIE'S TRADING DASHBOARD",
                "      " + report["now"],
                "=" * 55,
            ]
        )
    ]
    for index, account in enumerate(report["accounts"]):
        if index:
            chunks.append("")
        chunks.append(render_account(account))

    grand = report["grand"]
    direction = "🟢" if grand["total_gain"] >= 0 else "🔴"
    if grand["goal_met"]:
        goal_text = "✅ ACHIEVED"
    else:
        goal_text = "❌ Need $" + str(grand["goal_gap"]) + " more"
    chunks.append("")
    chunks.append(
        "\n".join(
            [
                "=" * 55,
                "   GRAND TOTAL — ALL ACCOUNTS",
                "=" * 55,
                "  Total Portfolio Value: $" + str(grand["total_value"]),
                "  Total Gain/Loss:       " + direction + " $" + str(grand["total_gain"]),
                "  Monthly Dividends:     $" + str(grand["monthly"]) + " " + goal_text,
            ]
        )
    )
    chunks.append("")
    chunks.append(render_journal(report["journal"]))
    chunks.append("")
    chunks.append("\n".join(["=" * 55, "      Always Moving Forward 💪", "=" * 55]))
    return "\n".join(chunks)


def collect_prices(symbols, fetcher=fetch_last_price) -> dict:
    prices = {}
    for symbol in symbols:
        try:
            prices[symbol] = fetcher(symbol)
        except QuoteError:
            prices[symbol] = None
    return prices


def _symbols(accounts: dict):
    symbols = []
    for holdings in accounts.values():
        symbols.extend(holdings)
    return symbols


def main(accounts: dict | None = None, trade_rows=None, prices: dict | None = None, fetcher=fetch_last_price, now: str | None = None) -> int:
    accounts = ACCOUNTS if accounts is None else accounts
    trade_rows = trades if trade_rows is None else trade_rows
    if now is None:
        now = datetime.now().strftime("%A %B %d, %Y - %I:%M %p")
    try:
        if prices is None:
            prices = collect_prices(_symbols(accounts), fetcher)
        report = build_report(accounts, trade_rows, prices, now=now)
    except (QuoteError, KeyError, TypeError, ValueError) as exc:
        print(exc)
        return 1
    print(render_dashboard(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
