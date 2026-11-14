"""Live portfolio tracker.

Pass prices in to stay offline. ``main`` fetches quotes and stops if any
symbol cannot be priced, so the total is never a silent partial sum.
"""

from __future__ import annotations

from portfolio import percent_change, portfolio
from quotes import QuoteError, fetch_last_price


def position_row(symbol: str, data: dict, current_price) -> dict:
    shares = float(data["shares"])
    buy = float(data["buy_price"])
    if shares < 0:
        raise ValueError(f"{symbol} shares must be non-negative")
    price = round(float(current_price), 2)
    if price <= 0:
        raise ValueError(f"{symbol} price must be positive")
    return {
        "symbol": symbol,
        "shares": data["shares"],
        "buy_price": data["buy_price"],
        "current_price": price,
        "position_value": round(shares * price, 2),
        "gain_loss": round((price - buy) * shares, 2),
        "percent_change": percent_change(price, buy),
    }


def build_tracker(holdings: dict, prices: dict) -> dict:
    rows = []
    for symbol, data in holdings.items():
        if symbol not in prices:
            raise KeyError(f"No price for {symbol}")
        rows.append(position_row(symbol, data, prices[symbol]))
    total_value = round(sum(row["position_value"] for row in rows), 2)
    total_gain = round(sum(row["gain_loss"] for row in rows), 2)
    return {
        "rows": rows,
        "total_value": total_value,
        "total_gain_loss": total_gain,
    }


def render_tracker(report: dict) -> str:
    lines = ["=" * 45, "      BERNIE'S PORTFOLIO TRACKER", "=" * 45]
    for row in report["rows"]:
        direction = "🟢" if row["gain_loss"] >= 0 else "🔴"
        lines.extend(
            [
                "",
                str(row["symbol"]),
                f"  Shares:          {row['shares']}",
                f"  Buy Price:       ${row['buy_price']}",
                f"  Current Price:   ${row['current_price']}",
                f"  Position Value:  ${row['position_value']}",
                f"  Gain/Loss:       {direction} ${row['gain_loss']} ({row['percent_change']}%)",
                "-" * 45,
            ]
        )
    direction = "🟢" if report["total_gain_loss"] >= 0 else "🔴"
    lines.extend(
        [
            "",
            f"TOTAL PORTFOLIO VALUE: ${report['total_value']}",
            f"TOTAL GAIN/LOSS:       {direction} ${report['total_gain_loss']}",
            "=" * 45,
        ]
    )
    return "\n".join(lines)


def collect_prices(holdings: dict, fetcher=fetch_last_price) -> dict:
    prices = {}
    failures = []
    for symbol in holdings:
        try:
            prices[symbol] = fetcher(symbol)
        except QuoteError as exc:
            failures.append(f"{symbol}: {exc}")
    if failures:
        detail = "\n".join(failures)
        raise QuoteError(f"Tracker stopped because live prices are incomplete.\n{detail}")
    return prices


def main(holdings: dict | None = None, prices: dict | None = None, fetcher=fetch_last_price) -> int:
    holdings = portfolio if holdings is None else holdings
    try:
        if prices is None:
            prices = collect_prices(holdings, fetcher)
        report = build_tracker(holdings, prices)
    except (QuoteError, KeyError, ValueError, TypeError) as exc:
        print(exc)
        return 1
    print(render_tracker(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
