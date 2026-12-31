"""Two-account trading dashboard.

The snapshot at the top is the portfolio in one screen: value, cost, gain,
dividend progress, mix, and the best and worst positions. A quote that fails
is marked ``est.`` and valued at its buy price. The other positions still
price normally. Running this file prints the report. Importing it does not.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from portfolio import (
    ACCOUNTS,
    HoldingsError,
    MIN_SHARES_FOR_CALL,
    MONTHLY_DIVIDEND_GOAL,
    load_book,
    percent_change,
    trades,
)
from quotes import QuoteError, fetch_annual_dividend, fetch_marked_quote

EASTERN = ZoneInfo("America/New_York")

UP_THRESHOLD = 10
DOWN_THRESHOLD = -5
STRIKE_BUFFER = 1.10
PREMIUM_RATE = 0.02
RULE = "=" * 72


def format_run_time(moment: datetime | None = None) -> str:
    """Format a run time in America/New_York with an ET label. DST comes from zoneinfo."""
    if moment is None:
        moment = datetime.now(EASTERN)
    elif moment.tzinfo is None:
        moment = moment.replace(tzinfo=EASTERN)
    else:
        moment = moment.astimezone(EASTERN)
    return moment.strftime("%A %B %d, %Y - %I:%M %p ET")


def _optional_number(value):
    if value is None or value == "":
        return None
    return float(value)


def money(amount) -> str:
    amount = float(amount)
    if amount < 0:
        return f"-${abs(amount):,.2f}"
    return f"${amount:,.2f}"


def money_or_unknown(amount) -> str:
    if amount is None:
        return "unknown"
    return money(amount)


def gain_phrase(amount, pct=None) -> str:
    if amount is None:
        return "unknown"
    mark = "🟢" if float(amount) >= 0 else "🔴"
    percent = "" if pct is None else f" ({float(pct):+.2f}%)"
    return f"{mark} {money(amount)}{percent}"


def _quote_parts(raw):
    """Accept a live float from tests, or a marked quote dict."""
    if raw is None:
        return None, True, "live", None
    if isinstance(raw, dict):
        price = raw.get("price")
        kind = raw.get("kind") or "live"
        note = None
        if kind == "close":
            stamp = raw.get("time")
            date_text = ""
            if stamp is not None:
                date_text = getattr(stamp, "date", lambda: stamp)()
                date_text = str(date_text)
            source = raw.get("source") or "yfinance history Close"
            note = f"completed close {date_text} ({source}); not a live price".strip()
        return price, False, kind, note
    return raw, False, "live", None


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
    buy = _optional_number(data.get("buy_price"))
    annual_div = _optional_number(data.get("annual_div"))
    if shares < 0:
        raise ValueError(f"{symbol} shares must be non-negative")
    if annual_div is not None and annual_div < 0:
        raise ValueError(f"{symbol} annual_div must be non-negative")
    price = None if current_price is None else round(float(current_price), 2)
    if price is not None and price <= 0:
        raise ValueError(f"{symbol} price must be positive")

    value = None if price is None else round(shares * price, 2)
    if buy is None or price is None:
        gain = None
        pct = None
    else:
        gain = round((price - buy) * shares, 2)
        pct = percent_change(price, buy)
    annual_income = None if annual_div is None else round(annual_div * shares, 2)
    call = None
    if price is not None and shares >= min_shares:
        contracts = int(shares // 100)
        call = {
            "contracts": contracts,
            "suggested_strike": round(price * strike_buffer, 2),
            "est_premium": round(price * premium_rate * 100 * contracts, 2),
        }
    if pct is None:
        band = "unknown"
    elif pct >= up_threshold:
        band = "gainer"
    elif pct <= down_threshold:
        band = "watch"
    else:
        band = "steady"
    return {
        "symbol": symbol,
        "shares": data["shares"],
        "buy_price": buy,
        "current_price": price,
        "estimated": estimated,
        "position_value": value,
        "cost_basis": None if buy is None else round(shares * buy, 2),
        "gain_loss": gain,
        "percent_change": pct,
        "annual_income": annual_income,
        "annual_div": annual_div,
        "call": call,
        "band": band,
    }


def _sum_known(rows, field):
    values = [row[field] for row in rows]
    if any(value is None for value in values):
        return None
    return round(sum(values), 2)


def build_account(
    name: str,
    holdings: dict,
    prices: dict,
    failures: dict | None = None,
    cash_amount=None,
) -> dict:
    failures = failures or {}
    positions = []
    errors = []
    for symbol, data in holdings.items():
        try:
            if not isinstance(data, dict):
                raise TypeError("holding must be a dict")
            raw = prices.get(symbol) if isinstance(prices, dict) else None
            price, estimated, kind, close_note = _quote_parts(raw)
            if estimated:
                price = data.get("buy_price")
            snapshot = position_snapshot(symbol, data, price, estimated=estimated)
            snapshot["quote_kind"] = "est." if estimated else kind
            if estimated:
                reason = failures.get(symbol) or "quote unavailable"
                if data.get("buy_price") is None:
                    snapshot["quote_note"] = f"{reason}; cost unknown, value not invented"
                else:
                    snapshot["quote_note"] = f"{reason}; valued at buy price"
            elif close_note:
                snapshot["quote_note"] = close_note
            positions.append(snapshot)
        except (KeyError, TypeError, ValueError) as exc:
            errors.append({"symbol": symbol, "error": str(exc)})
    securities_value = _sum_known(positions, "position_value")
    total_gain = _sum_known(positions, "gain_loss")
    total_divs = _sum_known(positions, "annual_income")
    total_cost = _sum_known(positions, "cost_basis")
    cash_value = None if cash_amount is None else round(float(cash_amount), 2)
    if securities_value is None:
        total_value = None
    elif cash_value is None:
        total_value = securities_value
    else:
        total_value = round(securities_value + cash_value, 2)
    monthly = None if total_divs is None else round(total_divs / 12, 2)
    return {
        "name": name,
        "positions": positions,
        "errors": errors,
        "cash": cash_value,
        "securities_value": securities_value,
        "total_value": total_value,
        "total_cost": total_cost,
        "total_gain": total_gain,
        "total_divs": total_divs,
        "monthly_divs": monthly,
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
    cost_values = [account["total_cost"] for account in report["accounts"]]
    div_values = [account["total_divs"] for account in report["accounts"]]
    total_cost = None if any(value is None for value in cost_values) else round(sum(cost_values), 2)
    annual = None if any(value is None for value in div_values) else round(sum(div_values), 2)
    known_values = [row["position_value"] if row["position_value"] is not None else 0 for row in positions]
    securities_total = sum(known_values)
    position_weights = display_weights(known_values, securities_total)
    for position, weight in zip(positions, position_weights):
        position["weight"] = weight
    account_totals = [account["total_value"] for account in report["accounts"]]
    if any(value is None for value in account_totals) or not total_value:
        account_weights = [None] * len(report["accounts"])
    else:
        account_weights = display_weights(account_totals, total_value)
    accounts = [
        {
            "name": account["name"],
            "value": account["total_value"],
            "weight": weight,
            "monthly": account["monthly_divs"],
            "cash": account.get("cash"),
        }
        for account, weight in zip(report["accounts"], account_weights)
    ]
    ranked = [row for row in positions if row["percent_change"] is not None]
    valued = [row for row in positions if row["position_value"] is not None]
    best = max(ranked, key=lambda row: row["percent_change"]) if ranked else None
    worst = min(ranked, key=lambda row: row["percent_change"]) if ranked else None
    largest = max(valued, key=lambda row: row["position_value"]) if valued else None
    estimated = [row for row in positions if row["estimated"]]
    closes = [row for row in positions if row.get("quote_kind") == "close"]
    calls = [row for row in positions if row["call"]]
    monthly = report["grand"]["monthly"]
    goal = report["grand"]["goal"]
    gain_pct = None if report["grand"]["total_gain"] is None or not total_cost else ratio_percent(report["grand"]["total_gain"], total_cost)
    return {
        "positions": positions,
        "errors": errors,
        "total_cost": total_cost,
        "annual_income": annual,
        "gain_pct": gain_pct,
        "yield_on_cost": None if annual is None or not total_cost else ratio_percent(annual, total_cost),
        "yield_on_value": None if annual is None or not total_value else ratio_percent(annual, total_value),
        "best": best,
        "worst": worst,
        "largest": largest,
        "accounts": accounts,
        "estimated": estimated,
        "closes": closes,
        "live_count": len(positions) - len(estimated) - len(closes),
        "call_contracts": sum(row["call"]["contracts"] for row in calls),
        "call_income": round(sum(row["call"]["est_premium"] for row in calls), 2),
        "goal_percent": None if monthly is None else goal_percent(monthly, goal),
        "bar": progress_bar(0 if monthly is None else monthly, goal),
    }


def build_report(
    accounts: dict,
    trade_rows,
    prices: dict,
    *,
    now: str,
    monthly_goal: float = MONTHLY_DIVIDEND_GOAL,
    failures: dict | None = None,
    cash: dict | None = None,
    as_of: str | None = None,
    source: str | None = None,
) -> dict:
    cash = cash or {}
    built = [
        build_account(name, holdings, prices, failures, cash.get(name) if name in cash else None)
        for name, holdings in accounts.items()
    ]
    div_values = [account["total_divs"] for account in built]
    annual = None if any(value is None for value in div_values) else sum(div_values)
    monthly = None if annual is None else round(annual / 12, 2)
    value_parts = [account["total_value"] for account in built]
    gain_parts = [account["total_gain"] for account in built]
    goal = float(monthly_goal)
    report = {
        "now": now,
        "as_of": as_of,
        "source": source,
        "accounts": built,
        "journal": journal_cash_flow(trade_rows or []),
        "grand": {
            "total_value": None if any(value is None for value in value_parts) else round(sum(value_parts), 2),
            "total_gain": None if any(value is None for value in gain_parts) else round(sum(gain_parts), 2),
            "monthly": monthly,
            "goal": goal,
            "goal_met": False if monthly is None else monthly >= goal,
            "goal_gap": None if monthly is None else round(goal - monthly, 2),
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
        quote = position.get("quote_kind") or ("est." if position["estimated"] else "live")
        buy = "unknown" if position["buy_price"] is None else f"{float(position['buy_price']):.2f}"
        last = "unknown" if position["current_price"] is None else f"{float(position['current_price']):.2f}"
        gain = "unknown" if position["gain_loss"] is None else f"{float(position['gain_loss']):>+12,.2f}"
        pct = "unknown" if position["percent_change"] is None else f"{float(position['percent_change']):>+7.2f}%"
        lines.append(
            "  "
            f"{position['symbol']:<6} "
            f"{shares_text(position['shares']):>8} "
            f"{buy:>8} "
            f"{last:>8} "
            f"{money_or_unknown(position['position_value']):>12} "
            f"{gain:>12} "
            f"{pct:>8} "
            f"{float(position.get('weight', 0)):>6.1f}% "
            f"{money_or_unknown(position['annual_income']):>10}  "
            f"{quote}"
        )
        if position.get("quote_note") and position.get("quote_kind") == "close":
            lines.append(f"         {position['quote_note']}")
    return lines


def render_status(insights: dict) -> str:
    lines = []
    if insights["estimated"]:
        names = ", ".join(row["symbol"] for row in insights["estimated"])
        lines.append(f"  Quotes failed for {names}. Those rows use the buy price when cost is known and are marked est.")
        for row in insights["estimated"]:
            note = row.get("quote_note")
            if note:
                lines.append(f"    {row['symbol']}: {note}")
    if insights.get("closes"):
        names = ", ".join(row["symbol"] for row in insights["closes"])
        lines.append(f"  {names} used a completed daily close, not a live price.")
        for row in insights["closes"]:
            note = row.get("quote_note")
            if note:
                lines.append(f"    {row['symbol']}: {note}")
    for error in insights["errors"]:
        lines.append(f"  Skipped {error['symbol']}: {error['error']}")
    return "\n".join(lines)


def render_snapshot(report: dict, insights: dict) -> str:
    grand = report["grand"]
    if grand["monthly"] is None:
        goal = f"unknown of {money(grand['goal'])}  dividend unknown"
    elif grand["goal_met"]:
        goal = f"{money(grand['monthly'])} of {money(grand['goal'])}  ✅ ACHIEVED"
    else:
        goal = f"{money(grand['monthly'])} of {money(grand['goal'])}  ❌ Need {money(grand['goal_gap'])} more"
    if any(row.get("weight") is None for row in insights["accounts"]):
        mix = "unknown"
    else:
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
        largest = (
            "n/a"
            if largest_pos is None
            else f"{largest_pos['symbol']} {largest_pos['weight']:.1f}% of priced positions"
        )
    estimated = len(insights["estimated"])
    closes = len(insights.get("closes") or [])
    quote_bits = [f"{insights['live_count']} live"]
    if closes:
        quote_bits.append(f"{closes} close")
    if estimated:
        quote_bits.append(f"{estimated} estimated")
    quotes = ", ".join(quote_bits)
    progress = "unknown" if insights["goal_percent"] is None else f"{insights['goal_percent']:.1f}%"
    lines = [
        "  SNAPSHOT",
        f"  Market value     {money_or_unknown(grand['total_value'])}",
        f"  Cost basis       {money_or_unknown(insights['total_cost'])}",
        f"  Unrealized       {gain_phrase(grand['total_gain'], insights['gain_pct'])}",
        f"  Monthly divs     {goal}",
        f"  Progress         {insights['bar']}  {progress}",
        f"  Mix              {mix}",
        f"  Largest          {largest}",
        f"  Best / worst     {movers}",
        f"  Quotes           {quotes}",
    ]
    cash_rows = [row for row in insights["accounts"] if row.get("cash") is not None]
    if cash_rows:
        cash_text = "  |  ".join(f"{row['name']} {money(row['cash'])}" for row in cash_rows)
        lines.append(f"  Cash             {cash_text}")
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

    gain_pct = (
        None
        if account["total_gain"] is None or not account["total_cost"]
        else ratio_percent(account["total_gain"], account["total_cost"])
    )
    lines.extend(
        [
            "",
            "  ACCOUNT SUMMARY",
            f"  Total Value:      {money_or_unknown(account['total_value'])}",
            f"  Total Cost:       {money_or_unknown(account['total_cost'])}",
            f"  Total Gain/Loss:  {gain_phrase(account['total_gain'], gain_pct)}",
            f"  Monthly Divs:     {money_or_unknown(account['monthly_divs'])}",
            f"  Annual Divs:      {money_or_unknown(account['total_divs'])}",
        ]
    )
    if account.get("cash") is not None:
        lines.append(f"  Cash:             {money(account['cash'])}")
    calls = [_call_text(position) for position in account["positions"] if position["call"]]
    gainers = []
    watching = []
    for position in account["positions"]:
        if position["percent_change"] is None:
            continue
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
    if grand["monthly"] is None:
        goal_text = "dividend unknown"
    elif grand["goal_met"]:
        goal_text = "✅ ACHIEVED"
    else:
        goal_text = f"❌ Need {money(grand['goal_gap'])} more"
    yield_cost = "unknown" if insights["yield_on_cost"] is None else f"{insights['yield_on_cost']:.2f}%"
    yield_value = "unknown" if insights["yield_on_value"] is None else f"{insights['yield_on_value']:.2f}%"
    lines = [
        RULE,
        "   GRAND TOTAL — ALL ACCOUNTS",
        RULE,
        f"  Total Portfolio Value: {money_or_unknown(grand['total_value'])}",
        f"  Total Cost Basis:      {money_or_unknown(insights['total_cost'])}",
        f"  Total Gain/Loss:       {gain_phrase(grand['total_gain'], insights['gain_pct'])}",
        f"  Monthly Dividends:     {money_or_unknown(grand['monthly'])} {goal_text}",
        f"  Annual Dividends:      {money_or_unknown(insights['annual_income'])}",
        f"  Yield on cost:         {yield_cost}",
        f"  Yield on value:        {yield_value}",
    ]
    if insights["accounts"]:
        if any(row.get("weight") is None for row in insights["accounts"]):
            mix = "unknown"
        else:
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
    return "\n".join(lines)


def render_dashboard(report: dict) -> str:
    insights = report.get("insights") or portfolio_insights(report)
    header_lines = [
        RULE,
        "      BERNIE'S TRADING DASHBOARD",
        "      " + report["now"],
    ]
    if report.get("as_of") or report.get("source"):
        header_lines.append(f"      As of: {report.get('as_of') or 'unknown'}")
        header_lines.append(f"      Source: {report.get('source') or 'unknown'}")
    header_lines.append(RULE)
    header = "\n".join(header_lines)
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


def collect_prices(symbols, fetcher=fetch_marked_quote):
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


def fill_missing_dividends(accounts: dict, fetcher=fetch_annual_dividend) -> dict:
    """Look up a missing annual dividend from Yahoo. Leave it unknown on failure."""
    filled = {}
    for name, holdings in accounts.items():
        filled[name] = {}
        for symbol, data in holdings.items():
            row = dict(data)
            if row.get("annual_div") is None:
                try:
                    quote = fetcher(symbol)
                    row["annual_div"] = quote["annual_div"]
                    row["dividend_source"] = quote["source"]
                except (QuoteError, KeyError, TypeError, ValueError):
                    row["annual_div"] = None
                    row["dividend_source"] = "unknown"
            filled[name][symbol] = row
    return filled


def _cli_holdings_path(argv):
    if argv is None:
        import argparse

        parser = argparse.ArgumentParser(description="Trading dashboard")
        parser.add_argument("--holdings", default=None, help="Path to the local holdings JSON file")
        return parser.parse_args().holdings
    if argv and "--holdings" in argv:
        index = list(argv).index("--holdings")
        if index + 1 < len(argv):
            return argv[index + 1]
    return None


def main(
    accounts: dict | None = None,
    trade_rows=None,
    prices: dict | None = None,
    fetcher=fetch_marked_quote,
    now: str | None = None,
    failures: dict | None = None,
    cash: dict | None = None,
    as_of: str | None = None,
    source: str | None = None,
    argv=(),
    clock=None,
    dividend_fetcher=fetch_annual_dividend,
) -> int:
    try:
        loaded_from_file = accounts is None
        if accounts is None:
            book = load_book(_cli_holdings_path(argv))
            accounts = book["accounts"]
            trade_rows = book["trades"] if trade_rows is None else trade_rows
            cash = book["cash"] if cash is None else cash
            as_of = book["as_of"] if as_of is None else as_of
            source = book["source"] if source is None else source
        else:
            trade_rows = [] if trade_rows is None else trade_rows
        if loaded_from_file or any(
            data.get("annual_div") is None for holdings in accounts.values() for data in holdings.values()
        ):
            accounts = fill_missing_dividends(accounts, dividend_fetcher)
        if now is None:
            moment = clock() if clock is not None else None
            now = format_run_time(moment)
        if prices is None:
            prices, fetched_failures = collect_prices(_symbols(accounts), fetcher)
            if failures is None:
                failures = fetched_failures
        report = build_report(
            accounts,
            trade_rows,
            prices,
            now=now,
            failures=failures,
            cash=cash,
            as_of=as_of,
            source=source,
        )
    except HoldingsError as exc:
        print(exc)
        return 1
    except (QuoteError, KeyError, TypeError, ValueError) as exc:
        print(exc)
        return 1
    print(render_dashboard(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
