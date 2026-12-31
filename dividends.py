"""Dividend income against the monthly goal.

A stored annual dividend is used as-is. When the holdings file leaves
``annual_div`` null or missing, the amount is looked up from Yahoo and
labeled with the field it came from. If Yahoo has no dividend, the row
says unknown. Nothing is invented.
"""

from __future__ import annotations

from portfolio import MONTHLY_DIVIDEND_GOAL, HoldingsError, load_book, portfolio
from quotes import QuoteError, fetch_annual_dividend


def position_income(shares, annual_div) -> dict:
    shares = float(shares)
    if shares < 0:
        raise ValueError("shares must be non-negative")
    if annual_div is None:
        return {
            "annual": None,
            "quarterly": None,
            "monthly": None,
            "pays": None,
            "unknown": True,
        }
    annual_div = float(annual_div)
    if annual_div < 0:
        raise ValueError("annual_div must be non-negative")
    annual = round(annual_div * shares, 2)
    return {
        "annual": annual,
        "quarterly": round(annual / 4, 2),
        "monthly": round(annual / 12, 2),
        "pays": annual_div > 0,
        "unknown": False,
    }


def resolve_dividends(holdings: dict, fetcher=fetch_annual_dividend) -> dict:
    """Fill missing annual dividends from Yahoo. Leave a failed lookup unknown."""
    resolved = {}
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
        else:
            row["dividend_source"] = row.get("dividend_source") or "holdings file"
        resolved[symbol] = row
    return resolved


def summarize_income(holdings: dict, monthly_goal: float = MONTHLY_DIVIDEND_GOAL) -> dict:
    if monthly_goal < 0:
        raise ValueError("monthly_goal must be non-negative")
    total_annual = 0.0
    unknown = []
    paying = []
    non_paying = []
    rows = []
    for symbol, data in holdings.items():
        income = position_income(data["shares"], data.get("annual_div"))
        source = data.get("dividend_source") or ("unknown" if income["unknown"] else "holdings file")
        if income["unknown"]:
            unknown.append(symbol)
        else:
            total_annual += income["annual"]
            (paying if income["pays"] else non_paying).append(symbol)
        rows.append(
            {
                "symbol": symbol,
                "shares": data["shares"],
                "annual_div": data.get("annual_div"),
                "dividend_source": source,
                **income,
            }
        )
    monthly = None if unknown else round(total_annual / 12, 2)
    goal = float(monthly_goal)
    gap = None if monthly is None else round(goal - monthly, 2)
    return {
        "rows": rows,
        "paying": paying,
        "non_paying": non_paying,
        "unknown": unknown,
        "total_annual": None if unknown else round(total_annual, 2),
        "total_quarterly": None if unknown else round(total_annual / 4, 2),
        "monthly": monthly,
        "goal": goal,
        "goal_met": False if monthly is None else monthly >= goal,
        "gap": gap,
    }


def _money(value) -> str:
    return "unknown" if value is None else f"${value}"


def render_dividends(report: dict) -> str:
    lines = ["=" * 45, "      DIVIDEND INCOME TRACKER", "=" * 45]
    for row in report["rows"]:
        lines.append("")
        lines.append(str(row["symbol"]))
        if row["unknown"]:
            lines.extend(
                [
                    f"  Shares:            {row['shares']}",
                    "  Dividend/Share:    unknown",
                    f"  Source:            {row['dividend_source']}",
                    "  Monthly Income:    unknown",
                    "  Quarterly Income:  unknown",
                    "  Annual Income:     unknown",
                ]
            )
        elif row["pays"]:
            lines.extend(
                [
                    f"  Shares:            {row['shares']}",
                    f"  Dividend/Share:    ${row['annual_div']}/year",
                    f"  Source:            {row['dividend_source']}",
                    f"  Monthly Income:    ${row['monthly']}",
                    f"  Quarterly Income:  ${row['quarterly']}",
                    f"  Annual Income:     ${row['annual']} 🟢",
                ]
            )
        else:
            lines.append("  No dividend paid ❌")
            lines.append(f"  Source:            {row['dividend_source']}")
        lines.append("-" * 45)

    if report["monthly"] is None:
        goal_status = "dividend unknown"
    elif report["goal_met"]:
        goal_status = "✅ ACHIEVED!"
    else:
        goal_status = f"❌ Need ${report['gap']} more/month"
    lines.extend(
        [
            "",
            "📊 DIVIDEND SUMMARY",
            "=" * 45,
            f"Paying Stocks:         {', '.join(report['paying'])}",
            f"Non Paying Stocks:     {', '.join(report['non_paying'])}",
            f"Unknown Dividends:     {', '.join(report['unknown'])}",
            "",
            f"TOTAL ANNUAL INCOME:   {_money(report['total_annual'])}",
            f"TOTAL QUARTERLY:       {_money(report['total_quarterly'])}",
            f"MONTHLY AVERAGE:       {_money(report['monthly'])}",
            f"GOAL: ${report['goal']}/month      {goal_status}",
            "=" * 45,
        ]
    )
    return "\n".join(lines)


def _cli_holdings_path(argv):
    if argv is None:
        import argparse

        parser = argparse.ArgumentParser(description="Dividend income tracker")
        parser.add_argument("--holdings", default=None, help="Path to the local holdings JSON file")
        return parser.parse_args().holdings
    return None


def main(
    holdings: dict | None = None,
    monthly_goal: float = MONTHLY_DIVIDEND_GOAL,
    fetcher=fetch_annual_dividend,
    argv=(),
) -> int:
    try:
        if holdings is None:
            holdings = load_book(_cli_holdings_path(argv))["portfolio"]
        holdings = resolve_dividends(holdings, fetcher)
        report = summarize_income(holdings, monthly_goal)
    except HoldingsError as exc:
        print(exc)
        return 1
    except (KeyError, TypeError, ValueError) as exc:
        print(exc)
        return 1
    print(render_dividends(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
