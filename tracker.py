"""Live portfolio tracker.

Pass prices in to stay offline. ``main`` fetches quotes and stops if any
symbol cannot be priced, so the total is never a silent partial sum.
"""

from __future__ import annotations

from portfolio import HoldingsError, load_book, percent_change, portfolio
from quotes import QuoteError, fetch_last_price


def position_row(symbol: str, data: dict, current_price) -> dict:
    shares = float(data["shares"])
    buy = data.get("buy_price")
    if shares < 0:
        raise ValueError(f"{symbol} shares must be non-negative")
    price = round(float(current_price), 2)
    if price <= 0:
        raise ValueError(f"{symbol} price must be positive")
    if buy is None:
        gain = None
        pct = None
    else:
        buy = float(buy)
        gain = round((price - buy) * shares, 2)
        pct = percent_change(price, buy)
    return {
        "symbol": symbol,
        "shares": data["shares"],
        "buy_price": data.get("buy_price"),
        "current_price": price,
        "position_value": round(shares * price, 2),
        "gain_loss": gain,
        "percent_change": pct,
    }


def build_tracker(holdings: dict, prices: dict) -> dict:
    rows = []
    for symbol, data in holdings.items():
        if symbol not in prices:
            raise KeyError(f"No price for {symbol}")
        rows.append(position_row(symbol, data, prices[symbol]))
    total_value = round(sum(row["position_value"] for row in rows), 2)
    gains = [row["gain_loss"] for row in rows]
    total_gain = None if any(gain is None for gain in gains) else round(sum(gains), 2)
    return {
        "rows": rows,
        "total_value": total_value,
        "total_gain_loss": total_gain,
    }


def render_tracker(report: dict) -> str:
    lines = ["=" * 45, "      BERNIE'S PORTFOLIO TRACKER", "=" * 45]
    for row in report["rows"]:
        if row["gain_loss"] is None:
            gain_text = "unknown (cost unknown)"
        else:
            direction = "🟢" if row["gain_loss"] >= 0 else "🔴"
            gain_text = f"{direction} ${row['gain_loss']} ({row['percent_change']}%)"
        buy_text = "unknown" if row["buy_price"] is None else f"${row['buy_price']}"
        lines.extend(
            [
                "",
                str(row["symbol"]),
                f"  Shares:          {row['shares']}",
                f"  Buy Price:       {buy_text}",
                f"  Current Price:   ${row['current_price']}",
                f"  Position Value:  ${row['position_value']}",
                f"  Gain/Loss:       {gain_text}",
                "-" * 45,
            ]
        )
    if report["total_gain_loss"] is None:
        total_gain = "unknown"
    else:
        direction = "🟢" if report["total_gain_loss"] >= 0 else "🔴"
        total_gain = f"{direction} ${report['total_gain_loss']}"
    lines.extend(
        [
            "",
            f"TOTAL PORTFOLIO VALUE: ${report['total_value']}",
            f"TOTAL GAIN/LOSS:       {total_gain}",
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


def _cli_holdings_path(argv):
    if argv is None:
        import argparse

        parser = argparse.ArgumentParser(description="Live portfolio tracker")
        parser.add_argument("--holdings", default=None, help="Path to the local holdings JSON file")
        return parser.parse_args().holdings
    return None


def main(holdings: dict | None = None, prices: dict | None = None, fetcher=fetch_last_price, argv=()) -> int:
    try:
        if holdings is None:
            holdings = load_book(_cli_holdings_path(argv))["portfolio"]
        if prices is None:
            prices = collect_prices(holdings, fetcher)
        report = build_tracker(holdings, prices)
    except HoldingsError as exc:
        print(exc)
        return 1
    except (QuoteError, KeyError, ValueError, TypeError) as exc:
        print(exc)
        return 1
    print(render_tracker(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
