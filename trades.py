"""Trade history log.

The file used to end before the net-cash line was printed. The summary now
includes that net figure: sells plus covered-call premium, minus buys.
"""

from __future__ import annotations

from portfolio import HoldingsError, load_book, trades


def line_total(trade: dict) -> float:
    if "shares" not in trade or "price" not in trade:
        raise KeyError("trade requires shares and price")
    try:
        shares = float(trade["shares"])
        price = float(trade["price"])
    except (TypeError, ValueError) as exc:
        raise ValueError("shares and price must be numbers") from exc
    if shares < 0 or price < 0:
        raise ValueError("shares and price must be non-negative")
    return round(shares * price, 2)


def summarize_trades(trade_rows) -> dict:
    bought = 0.0
    sold = 0.0
    premium = 0.0
    counts = {"BUY": 0, "SELL": 0, "COVERED CALL": 0}
    unknown = []
    rows = []
    for trade in trade_rows:
        total = line_total(trade)
        kind = str(trade.get("type", "")).upper()
        rows.append({**trade, "type": kind, "total": total})
        if kind == "BUY":
            bought += total
            counts[kind] += 1
        elif kind == "SELL":
            sold += total
            counts[kind] += 1
        elif kind == "COVERED CALL":
            premium += total
            counts[kind] += 1
        else:
            unknown.append({**trade, "total": total})
    return {
        "rows": rows,
        "total_bought": round(bought, 2),
        "total_sold": round(sold, 2),
        "total_premium": round(premium, 2),
        "net_cash_flow": round(sold + premium - bought, 2),
        "trading_cash_flow": round(sold - bought, 2),
        "counts": counts,
        "unknown": unknown,
    }


def render_trades(report: dict) -> str:
    lines = [
        "=" * 60,
        "            TRADE HISTORY LOG",
        "=" * 60,
        f"{'Date':<12} {'Type':<14} {'Stock':<7} {'Shares':<8} {'Price':<8} {'Total'}",
        "-" * 60,
    ]
    for row in report["rows"]:
        lines.append(
            f"{row['date']:<12} {row['type']:<14} {row['stock']:<7} "
            f"{row['shares']:<8} ${row['price']:<7} ${row['total']}"
        )
    direction = "🟢" if report["net_cash_flow"] >= 0 else "🔴"
    lines.extend(
        [
            "-" * 60,
            "",
            "📊 TRADE SUMMARY",
            "=" * 60,
            f"TOTAL INVESTED:           ${report['total_bought']}",
            f"TOTAL SOLD:               ${report['total_sold']}",
            f"TOTAL PREMIUM COLLECTED:  ${report['total_premium']}",
            f"NET CASH FLOW:            {direction} ${report['net_cash_flow']}",
        ]
    )
    if report["unknown"]:
        labels = ", ".join(str(row.get("type", "?")) for row in report["unknown"])
        lines.append(f"UNRECOGNIZED TYPES:       {labels}")
    return "\n".join(lines)


def _cli_holdings_path(argv):
    if argv is None:
        import argparse

        parser = argparse.ArgumentParser(description="Trade history log")
        parser.add_argument("--holdings", default=None, help="Path to the local holdings JSON file")
        return parser.parse_args().holdings
    return None


def main(trade_rows=None, argv=()) -> int:
    try:
        if trade_rows is None:
            trade_rows = load_book(_cli_holdings_path(argv))["trades"]
        report = summarize_trades(trade_rows)
    except HoldingsError as exc:
        print(exc)
        return 1
    except (KeyError, TypeError, ValueError) as exc:
        print(exc)
        return 1
    print(render_trades(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
