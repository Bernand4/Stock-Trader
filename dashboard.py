"""Two-account trading dashboard.

The snapshot at the top is the portfolio in one screen: value, cost, gain,
dividend progress, mix, and the best and worst positions. A quote that fails
is marked ``est.`` and valued at its buy price. The other positions still
price normally. Running this file prints the report. Importing it does not.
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
RULE = "=" * 72

JOURNAL_NOTE = [
    "  📝 JOURNAL NOTE — AAOI May 11 2026",
    "  Panic sold 8 shares at $163.82 — bought at $166.80",
    "  Loss: -$23.84 — Stock has since recovered.",
    "  Lesson: Stick to the plan. No panic selling.",
]


def money(amount) -> str:
    amount = float(amount)
    if amount < 0:
        return f"-${abs(amount):,.2f}"
    return f"${amount:,.2f}"


def gain_phrase(amount, pct=None) -> str:
    mark = "🟢" if float(amount) >= 0 else "🔴"
    percent = "" if pct is None else f" ({float(pct):+.2f}%)"
    return f"{mark} {money(amount)}{percent}"


def ratio_percent(part, whole) -> float:
    if not whole:
        return 0.0
    return round(float(part) / float(whole) * 100, 2)


def display_weights(amounts, total) -> list[float]:
    """One-decimal weights that add up to 100 when there is something to split."""
    if not amounts:
        return []
    if not total:
        return [0.0] * len(amounts)
    rounded = [round(float(amount) / float(total) * 100, 1) for amount in amounts]
    rounded[-1] = round(rounded[-1] + (100.0 - sum(rounded)), 1)
    return rounded


def goal_percent(monthly, goal) -> float:
    if goal <= 0:
        return 0.0
    return round(float(monthly) / float(goal) * 100, 1)


def progress_bar(current, goal, width: int = 20) -> str:
    if goal <= 0 or current <= 0:
        return "░" * width
    filled = int(round(min(float(current) / float(goal), 1) * width))
    filled = max(0, min(width, filled))
    return "█" * filled + "░" * (width - filled)


def shares_text(value) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.4f}".rstrip("0").rstrip(".")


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


def build_account(name: str, holdings: dict, prices: dict, failures: dict | None = None) -> dict:
    failures = failures or {}
    positions = []
    errors = []
    for symbol, data in holdings.items():
        try:
            if not isinstance(data, dict):
                raise TypeError("holding must be a dict")
            raw = prices.get(symbol) if isinstance(prices, dict) else None
            estimated = raw is None
            price = data["buy_price"] if estimated else raw
            snapshot = position_snapshot(symbol, data, price, estimated=estimated)
            if estimated:
                snapshot["quote_note"] = failures.get(symbol) or "quote unavailable; valued at buy price"
            positions.append(snapshot)
        except (KeyError, TypeError, ValueError) as exc:
            errors.append({"symbol": symbol, "error": str(exc)})
    total_value = round(sum(row["position_value"] for row in positions), 2)
    total_gain = round(sum(row["gain_loss"] for row in positions), 2)
    total_divs = round(sum(row["annual_income"] for row in positions), 2)
    total_cost = round(sum(row["cost_basis"] for row in positions), 2)
    return {
        "name": name,
        "positions": positions,
        "errors": errors,
        "total_value": total_value,
        "total_cost": total_cost,
        "total_gain": total_gain,
        "total_divs": total_divs,
        "monthly_divs": round(total_divs / 12, 2),
    }


def journal_cash_flow(trade_rows) -> dict:
    """Cash flow counts buys and sells only, as the original report did.

    Covered-call premium is reported on its own line and is not part of the
    net. A bad row is skipped instead of dropping the whole journal.
    """
    bought = 0.0
    sold = 0.0
    premium = 0.0
    counts = {"BUY": 0, "SELL": 0, "COVERED CALL": 0, "OTHER": 0}
    rows = []
    errors = []
    by_account: dict = {}
    for index, trade in enumerate(trade_rows, start=1):
        try:
            if not isinstance(trade, dict):
                raise TypeError("trade must be a dict")
            shares = float(trade["shares"])
            price = float(trade["price"])
            if shares < 0 or price < 0:
                raise ValueError("shares and price must be non-negative")
            kind = str(trade.get("type", "")).upper()
            if not kind:
                raise KeyError("type")
        except (KeyError, TypeError, ValueError) as exc:
            errors.append({"index": index, "error": str(exc)})
            continue
        total = round(shares * price, 2)
        account = trade.get("account") or "Unknown"
        rows.append({**trade, "type": kind, "total": total, "account": account})
        bucket = by_account.setdefault(account, {"bought": 0.0, "sold": 0.0, "premium": 0.0})
        if kind == "BUY":
            bought += total
            counts[kind] += 1
            bucket["bought"] += total
        elif kind == "SELL":
            sold += total
            counts[kind] += 1
            bucket["sold"] += total
        elif kind == "COVERED CALL":
            premium += total
            counts[kind] += 1
            bucket["premium"] += total
        else:
            counts["OTHER"] += 1
    for bucket in by_account.values():
        bucket["bought"] = round(bucket["bought"], 2)
        bucket["sold"] = round(bucket["sold"], 2)
        bucket["premium"] = round(bucket["premium"], 2)
    return {
        "rows": rows,
        "errors": errors,
        "total_bought": round(bought, 2),
        "total_sold": round(sold, 2),
        "total_premium": round(premium, 2),
        "net": round(sold - bought, 2),
        "counts": counts,
        "count": len(rows),
        "by_account": by_account,
    }


def portfolio_insights(report: dict) -> dict:
    positions = []
    errors = []
    for account in report["accounts"]:
        for error in account["errors"]:
            errors.append({**error, "account": account["name"]})
        for position in account["positions"]:
            position["account"] = account["name"]
            positions.append(position)

    total_value = report["grand"]["total_value"]
    total_cost = round(sum(account["total_cost"] for account in report["accounts"]), 2)
    annual = round(sum(account["total_divs"] for account in report["accounts"]), 2)
    position_weights = display_weights([row["position_value"] for row in positions], total_value)
    for position, weight in zip(positions, position_weights):
        position["weight"] = weight
    account_weights = display_weights([account["total_value"] for account in report["accounts"]], total_value)
    accounts = [
        {
            "name": account["name"],
            "value": account["total_value"],
            "weight": weight,
            "monthly": account["monthly_divs"],
        }
        for account, weight in zip(report["accounts"], account_weights)
    ]
    best = max(positions, key=lambda row: row["percent_change"]) if positions else None
    worst = min(positions, key=lambda row: row["percent_change"]) if positions else None
    largest = max(positions, key=lambda row: row["position_value"]) if positions else None
    estimated = [row for row in positions if row["estimated"]]
    calls = [row for row in positions if row["call"]]
    monthly = report["grand"]["monthly"]
    goal = report["grand"]["goal"]
    return {
        "positions": positions,
        "errors": errors,
        "total_cost": total_cost,
        "annual_income": annual,
        "gain_pct": ratio_percent(report["grand"]["total_gain"], total_cost),
        "yield_on_cost": ratio_percent(annual, total_cost),
        "yield_on_value": ratio_percent(annual, total_value),
        "best": best,
        "worst": worst,
        "largest": largest,
        "accounts": accounts,
        "estimated": estimated,
        "live_count": len(positions) - len(estimated),
        "call_contracts": sum(row["call"]["contracts"] for row in calls),
        "call_income": round(sum(row["call"]["est_premium"] for row in calls), 2),
        "goal_percent": goal_percent(monthly, goal),
        "bar": progress_bar(monthly, goal),
    }


def build_report(
    accounts: dict,
    trade_rows,
    prices: dict,
    *,
    now: str,
    monthly_goal: float = MONTHLY_DIVIDEND_GOAL,
    failures: dict | None = None,
) -> dict:
    built = [build_account(name, holdings, prices, failures) for name, holdings in accounts.items()]
    annual = sum(account["total_divs"] for account in built)
    monthly = round(annual / 12, 2)
    goal = float(monthly_goal)
    report = {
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
    report["insights"] = portfolio_insights(report)
    return report


def _call_text(position: dict) -> str:
    call = position["call"]
    return (
        f"{position['symbol']} - {call['contracts']} contract(s) | "
        f"Strike ~{money(call['suggested_strike'])} | Est. {money(call['est_premium'])}"
    )


def render_positions_table(positions: list) -> list[str]:
    header = (
        f"  {'Symbol':<6} {'Shares':>8} {'Buy':>8} {'Last':>8} "
        f"{'Value':>12} {'Gain':>12} {'Gain%':>8} {'Alloc':>7} {'Div/yr':>10}  Quote"
    )
    lines = [header, "  " + "-" * (len(header) - 2)]
    for position in positions:
        quote = "est." if position["estimated"] else "live"
        lines.append(
            "  "
            f"{position['symbol']:<6} "
            f"{shares_text(position['shares']):>8} "
            f"{float(position['buy_price']):>8.2f} "
            f"{float(position['current_price']):>8.2f} "
            f"{money(position['position_value']):>12} "
            f"{float(position['gain_loss']):>+12,.2f} "
            f"{float(position['percent_change']):>+7.2f}% "
            f"{float(position.get('weight', 0)):>6.1f}% "
            f"{money(position['annual_income']):>10}  "
            f"{quote}"
        )
    return lines


def render_status(insights: dict) -> str:
    lines = []
    if insights["estimated"]:
        names = ", ".join(row["symbol"] for row in insights["estimated"])
        lines.append(f"  Quotes failed for {names}. Those rows use the buy price and are marked est.")
        for row in insights["estimated"]:
            note = row.get("quote_note")
            if note:
                lines.append(f"    {row['symbol']}: {note}")
    for error in insights["errors"]:
        lines.append(f"  Skipped {error['symbol']}: {error['error']}")
    return "\n".join(lines)


def render_snapshot(report: dict, insights: dict) -> str:
    grand = report["grand"]
    if grand["goal_met"]:
        goal = f"{money(grand['monthly'])} of {money(grand['goal'])}  ✅ ACHIEVED"
    else:
        goal = f"{money(grand['monthly'])} of {money(grand['goal'])}  ❌ Need {money(grand['goal_gap'])} more"
    mix = "  |  ".join(f"{row['name']} {row['weight']:.1f}%" for row in insights["accounts"]) or "no accounts"
    if insights["best"] is None:
        movers = "n/a"
        largest = "n/a"
    else:
        best = insights["best"]
        worst = insights["worst"]
        if best["symbol"] == worst["symbol"]:
            movers = f"{best['symbol']} {best['percent_change']:+.2f}%"
        elif best["percent_change"] == worst["percent_change"]:
            movers = f"all positions {best['percent_change']:+.2f}%"
        else:
            movers = (
                f"{best['symbol']} {best['percent_change']:+.2f}%  |  "
                f"{worst['symbol']} {worst['percent_change']:+.2f}%"
            )
        largest_pos = insights["largest"]
        largest = f"{largest_pos['symbol']} {largest_pos['weight']:.1f}% of the portfolio"
    estimated = len(insights["estimated"])
    quotes = f"{insights['live_count']} live" if not estimated else f"{insights['live_count']} live, {estimated} estimated"
    lines = [
        "  SNAPSHOT",
        f"  Market value     {money(grand['total_value'])}",
        f"  Cost basis       {money(insights['total_cost'])}",
        f"  Unrealized       {gain_phrase(grand['total_gain'], insights['gain_pct'])}",
        f"  Monthly divs     {goal}",
        f"  Progress         {insights['bar']}  {insights['goal_percent']:.1f}%",
        f"  Mix              {mix}",
        f"  Largest          {largest}",
        f"  Best / worst     {movers}",
        f"  Quotes           {quotes}",
    ]
    if insights["call_contracts"]:
        lines.append(
            f"  Covered calls    {insights['call_contracts']} contract(s), "
            f"estimated premium {money(insights['call_income'])}"
        )
        lines.append("                   Premium is 2% of the share price, not a live option quote.")
    return "\n".join(lines)


def render_account(account: dict) -> str:
    lines = [RULE, "   " + account["name"].upper(), RULE]
    if account["positions"]:
        lines.extend(render_positions_table(account["positions"]))
    else:
        lines.append("  No positions.")
    for error in account["errors"]:
        lines.append(f"  Skipped {error['symbol']}: {error['error']}")

    gain_pct = ratio_percent(account["total_gain"], account["total_cost"])
    lines.extend(
        [
            "",
            "  ACCOUNT SUMMARY",
            f"  Total Value:      {money(account['total_value'])}",
            f"  Total Cost:       {money(account['total_cost'])}",
            f"  Total Gain/Loss:  {gain_phrase(account['total_gain'], gain_pct)}",
            f"  Monthly Divs:     {money(account['monthly_divs'])}",
            f"  Annual Divs:      {money(account['total_divs'])}",
        ]
    )
    calls = [_call_text(position) for position in account["positions"] if position["call"]]
    gainers = []
    watching = []
    for position in account["positions"]:
        label = f"{position['symbol']} {position['percent_change']:+.2f}%"
        if position["band"] == "gainer":
            gainers.append(label)
        elif position["band"] == "watch":
            watching.append(label)
    if calls:
        lines.extend(["", "  COVERED CALL OPPORTUNITIES"])
        lines.extend("  ✅ " + call for call in calls)
    if gainers:
        lines.extend(["", "  🚀 Big Gainers: " + ", ".join(gainers)])
    if watching:
        lines.extend(["", "  ⚠️  Watch List:  " + ", ".join(watching)])
    return "\n".join(lines)


def render_grand(report: dict, insights: dict) -> str:
    grand = report["grand"]
    if grand["goal_met"]:
        goal_text = "✅ ACHIEVED"
    else:
        goal_text = f"❌ Need {money(grand['goal_gap'])} more"
    lines = [
        RULE,
        "   GRAND TOTAL — ALL ACCOUNTS",
        RULE,
        f"  Total Portfolio Value: {money(grand['total_value'])}",
        f"  Total Cost Basis:      {money(insights['total_cost'])}",
        f"  Total Gain/Loss:       {gain_phrase(grand['total_gain'], insights['gain_pct'])}",
        f"  Monthly Dividends:     {money(grand['monthly'])} {goal_text}",
        f"  Annual Dividends:      {money(insights['annual_income'])}",
        f"  Yield on cost:         {insights['yield_on_cost']:.2f}%",
        f"  Yield on value:        {insights['yield_on_value']:.2f}%",
    ]
    if insights["accounts"]:
        mix = "  |  ".join(f"{row['name']} {row['weight']:.1f}%" for row in insights["accounts"])
        lines.append(f"  Account mix:           {mix}")
    return "\n".join(lines)


def render_journal(journal: dict) -> str:
    lines = [RULE, "   TRADE JOURNAL — ALL TRANSACTIONS", RULE]
    if not journal["rows"] and not journal["errors"]:
        lines.append("  No trades.")
    for row in journal["rows"]:
        lines.append(
            f"  {row['date']}  {row['type']:<14} {row['stock']:<6} "
            f"{shares_text(row['shares']):>8} sh  {money(row['price']):>10}  "
            f"{money(row['total']):>12}  {row['account']}"
        )
    for error in journal["errors"]:
        lines.append(f"  Skipped trade {error['index']}: {error['error']}")
    counts = journal["counts"]
    lines.extend(
        [
            "",
            "  JOURNAL SUMMARY",
            f"  Trades:           {journal['count']} ({counts['BUY']} buys, {counts['SELL']} sells)",
            f"  Total Bought:     {money(journal['total_bought'])}",
            f"  Total Sold:       {money(journal['total_sold'])}",
            f"  Premium:          {money(journal['total_premium'])}",
            f"  Net Cash Flow:    {gain_phrase(journal['net'])}  (sells minus buys)",
        ]
    )
    if journal["by_account"]:
        bits = []
        for name, bucket in journal["by_account"].items():
            net = round(bucket["sold"] - bucket["bought"], 2)
            bits.append(f"{name} {gain_phrase(net)}")
        lines.append("  By account:       " + "  |  ".join(bits))
    if counts["OTHER"]:
        lines.append(f"  Unrecognized:     {counts['OTHER']} (not included in the net)")
    lines.extend(["", *JOURNAL_NOTE])
    return "\n".join(lines)


def render_dashboard(report: dict) -> str:
    insights = report.get("insights") or portfolio_insights(report)
    header = "\n".join(
        [
            RULE,
            "      BERNIE'S TRADING DASHBOARD",
            "      " + report["now"],
            RULE,
        ]
    )
    chunks = [header]
    status = render_status(insights)
    if status:
        chunks.append(status)
    chunks.append(render_snapshot(report, insights))
    chunks.extend(render_account(account) for account in report["accounts"])
    chunks.append(render_grand(report, insights))
    chunks.append(render_journal(report["journal"]))
    chunks.append("\n".join([RULE, "      Always Moving Forward 💪", RULE]))
    return "\n\n".join(chunks)


def collect_prices(symbols, fetcher=fetch_last_price):
    prices = {}
    failures = {}
    for symbol in symbols:
        try:
            prices[symbol] = fetcher(symbol)
        except QuoteError as exc:
            prices[symbol] = None
            failures[symbol] = str(exc)
    return prices, failures


def _symbols(accounts: dict):
    symbols = []
    for holdings in accounts.values():
        symbols.extend(holdings)
    return symbols


def main(
    accounts: dict | None = None,
    trade_rows=None,
    prices: dict | None = None,
    fetcher=fetch_last_price,
    now: str | None = None,
    failures: dict | None = None,
) -> int:
    accounts = ACCOUNTS if accounts is None else accounts
    trade_rows = trades if trade_rows is None else trade_rows
    if now is None:
        now = datetime.now().strftime("%A %B %d, %Y - %I:%M %p")
    try:
        if prices is None:
            prices, fetched_failures = collect_prices(_symbols(accounts), fetcher)
            if failures is None:
                failures = fetched_failures
        report = build_report(accounts, trade_rows, prices, now=now, failures=failures)
    except (QuoteError, KeyError, TypeError, ValueError) as exc:
        print(exc)
        return 1
    print(render_dashboard(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
