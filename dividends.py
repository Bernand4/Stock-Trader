"""Dividend income against the monthly goal.

Income is the stored annual dividend per share times shares. Nothing here
calls the network.
"""

from __future__ import annotations

from portfolio import MONTHLY_DIVIDEND_GOAL, portfolio


def position_income(shares, annual_div) -> dict:
    shares = float(shares)
    annual_div = float(annual_div)
    if shares < 0:
        raise ValueError("shares must be non-negative")
    if annual_div < 0:
        raise ValueError("annual_div must be non-negative")
    annual = round(annual_div * shares, 2)
    return {
        "annual": annual,
        "quarterly": round(annual / 4, 2),
        "monthly": round(annual / 12, 2),
        "pays": annual_div > 0,
    }


def summarize_income(holdings: dict, monthly_goal: float = MONTHLY_DIVIDEND_GOAL) -> dict:
    if monthly_goal < 0:
        raise ValueError("monthly_goal must be non-negative")
    total_annual = 0.0
    paying = []
    non_paying = []
    rows = []
    for symbol, data in holdings.items():
        income = position_income(data["shares"], data["annual_div"])
        total_annual += income["annual"]
        (paying if income["pays"] else non_paying).append(symbol)
        rows.append(
            {
                "symbol": symbol,
                "shares": data["shares"],
                "annual_div": data["annual_div"],
                **income,
            }
        )
    monthly = round(total_annual / 12, 2)
    goal = float(monthly_goal)
    gap = round(goal - monthly, 2)
    return {
        "rows": rows,
        "paying": paying,
        "non_paying": non_paying,
        "total_annual": round(total_annual, 2),
        "total_quarterly": round(total_annual / 4, 2),
        "monthly": monthly,
        "goal": goal,
        "goal_met": monthly >= goal,
        "gap": gap,
    }


def render_dividends(report: dict) -> str:
    lines = ["=" * 45, "      DIVIDEND INCOME TRACKER", "=" * 45]
    for row in report["rows"]:
        lines.append("")
        lines.append(str(row["symbol"]))
        if row["pays"]:
            lines.extend(
                [
                    f"  Shares:            {row['shares']}",
                    f"  Dividend/Share:    ${row['annual_div']}/year",
                    f"  Monthly Income:    ${row['monthly']}",
                    f"  Quarterly Income:  ${row['quarterly']}",
                    f"  Annual Income:     ${row['annual']} 🟢",
                ]
            )
        else:
            lines.append("  No dividend paid ❌")
        lines.append("-" * 45)

    if report["goal_met"]:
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
            "",
            f"TOTAL ANNUAL INCOME:   ${report['total_annual']}",
            f"TOTAL QUARTERLY:       ${report['total_quarterly']}",
            f"MONTHLY AVERAGE:       ${report['monthly']}",
            f"GOAL: ${report['goal']}/month      {goal_status}",
            "=" * 45,
        ]
    )
    return "\n".join(lines)


def main(holdings: dict | None = None, monthly_goal: float = MONTHLY_DIVIDEND_GOAL) -> int:
    holdings = portfolio if holdings is None else holdings
    try:
        report = summarize_income(holdings, monthly_goal)
    except (KeyError, TypeError, ValueError) as exc:
        print(exc)
        return 1
    print(render_dividends(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
