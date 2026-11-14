"""Price alerts against buy price.

Up 10% or more is a big-gainer alert. Down 5% or more is a watch alert.
Smaller gains are "holding steady". A flat or smaller loss is still listed on
the watch list, which is the historical behavior of this script.
"""

from __future__ import annotations

from portfolio import percent_change, portfolio
from quotes import QuoteError, fetch_last_price

UP_THRESHOLD = 10
DOWN_THRESHOLD = -5


def classify_change(pct_change, up: float = UP_THRESHOLD, down: float = DOWN_THRESHOLD):
    """Return ``(category, message)`` for an already-rounded percent change."""
    pct = float(pct_change)
    if pct >= up:
        return "gainer", f"🚀 UP {pct}% — Consider Covered Call or Taking Profits"
    if pct <= down:
        return "watch", f"⚠️  DOWN {pct}% — Watch Closely"
    if pct > 0:
        return "steady", f"🟢 UP {pct}% — Holding Steady"
    return "watch", f"🔴 DOWN {pct}% — Monitor Position"


def evaluate_position(symbol: str, buy_price, current_price, up: float = UP_THRESHOLD, down: float = DOWN_THRESHOLD) -> dict:
    price = round(float(current_price), 2)
    if price <= 0:
        raise ValueError(f"{symbol} price must be positive")
    pct = percent_change(price, buy_price)
    category, message = classify_change(pct, up, down)
    signed = f"{'+' if pct >= 0 else ''}{pct}%"
    return {
        "symbol": symbol,
        "buy_price": buy_price,
        "current_price": price,
        "pct_change": pct,
        "signed_change": signed,
        "category": category,
        "message": message,
    }


def build_alerts(holdings: dict, prices: dict, up: float = UP_THRESHOLD, down: float = DOWN_THRESHOLD) -> dict:
    rows = []
    errors = []
    for symbol, data in holdings.items():
        price = prices.get(symbol)
        if price is None:
            errors.append({"symbol": symbol, "error": "no price"})
            continue
        try:
            rows.append(evaluate_position(symbol, data["buy_price"], price, up, down))
        except (KeyError, TypeError, ValueError) as exc:
            errors.append({"symbol": symbol, "error": str(exc)})
    buckets = {"gainer": [], "watch": [], "steady": []}
    for row in rows:
        buckets[row["category"]].append(row["symbol"])
    return {"rows": rows, "errors": errors, "buckets": buckets, "up": up, "down": down}


def render_alerts(report: dict) -> str:
    lines = ["=" * 50, "           PRICE ALERTS", "=" * 50]
    for row in report["rows"]:
        lines.extend(
            [
                "",
                str(row["symbol"]),
                f"  Buy Price:     ${row['buy_price']}",
                f"  Current Price: ${row['current_price']}",
                f"  Change:        {row['signed_change']}",
                f"  Alert:         {row['message']}",
                "-" * 50,
            ]
        )
    for error in report["errors"]:
        lines.extend(
            [
                "",
                str(error["symbol"]),
                f"  Alert:         ❌ {error['error']}",
                "-" * 50,
            ]
        )

    buckets = report["buckets"]
    lines.extend(["", "📊 ALERT SUMMARY", "=" * 50])
    if buckets["gainer"]:
        lines.append(f"🚀 Big Gainers:  {', '.join(buckets['gainer'])}")
    if buckets["watch"]:
        lines.append(f"⚠️  Watch List:   {', '.join(buckets['watch'])}")
    if buckets["steady"]:
        lines.append(f"🟢 Holding Steady: {', '.join(buckets['steady'])}")
    if not buckets["gainer"] and not buckets["watch"]:
        lines.append("✅ All positions within normal range")
    lines.append("=" * 50)
    return "\n".join(lines)


def collect_prices(holdings: dict, fetcher=fetch_last_price) -> dict:
    prices = {}
    for symbol in holdings:
        try:
            prices[symbol] = fetcher(symbol)
        except QuoteError:
            prices[symbol] = None
    return prices


def main(holdings: dict | None = None, prices: dict | None = None, fetcher=fetch_last_price) -> int:
    holdings = portfolio if holdings is None else holdings
    try:
        if prices is None:
            prices = collect_prices(holdings, fetcher)
        report = build_alerts(holdings, prices)
    except (TypeError, ValueError) as exc:
        print(exc)
        return 1
    print(render_alerts(report))
    if holdings and not report["rows"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
