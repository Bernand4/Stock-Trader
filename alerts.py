"""Price alerts against buy price.

Each symbol produces one row. A gain at or above the up threshold, or a loss
at or below the down threshold, is an alert. Smaller moves are shown once and
are not copied onto the watch list. Pass ``suppress`` with symbols already
reported to skip them.

Defaults are +10% and -5%. ``--up`` / ``--down`` override ``ALERT_UP_THRESHOLD``
and ``ALERT_DOWN_THRESHOLD``, which override the defaults.
"""

from __future__ import annotations

import argparse
import os
import sys

from portfolio import HoldingsError, load_book, percent_change, portfolio
from quotes import QuoteError, fetch_last_price, normalize_symbol

UP_THRESHOLD = 10.0
DOWN_THRESHOLD = -5.0
ALERT_CATEGORIES = ("gainer", "watch")


class ThresholdError(ValueError):
    """An alert threshold is missing or points the wrong way."""


def _as_float(value, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ThresholdError(f"{label} must be a number") from exc
    if number != number:
        raise ThresholdError(f"{label} must be a number")
    return number


def validate_thresholds(up: float, down: float) -> None:
    if up <= 0:
        raise ThresholdError("UP threshold must be positive")
    if down >= 0:
        raise ThresholdError("DOWN threshold must be negative")


def resolve_thresholds(up=None, down=None, environ: dict | None = None) -> tuple[float, float]:
    """Defaults, then environment, then explicit arguments."""
    resolved_up = float(UP_THRESHOLD)
    resolved_down = float(DOWN_THRESHOLD)
    if environ is not None:
        raw_up = environ.get("ALERT_UP_THRESHOLD")
        raw_down = environ.get("ALERT_DOWN_THRESHOLD")
        if raw_up is not None and str(raw_up).strip() != "":
            resolved_up = _as_float(raw_up, "ALERT_UP_THRESHOLD")
        if raw_down is not None and str(raw_down).strip() != "":
            resolved_down = _as_float(raw_down, "ALERT_DOWN_THRESHOLD")
    if up is not None:
        resolved_up = _as_float(up, "up")
    if down is not None:
        resolved_down = _as_float(down, "down")
    validate_thresholds(resolved_up, resolved_down)
    return resolved_up, resolved_down


def classify_change(pct_change, up: float = UP_THRESHOLD, down: float = DOWN_THRESHOLD):
    """Return ``(category, message)`` for an already-rounded percent change."""
    validate_thresholds(float(up), float(down))
    pct = float(pct_change)
    if pct >= up:
        return "gainer", f"🚀 UP {pct}% — Consider Covered Call or Taking Profits"
    if pct <= down:
        return "watch", f"⚠️  DOWN {pct}% — Watch Closely"
    if pct > 0:
        return "steady", f"🟢 UP {pct}% — Holding Steady"
    if pct == 0:
        return "flat", f"⚪ FLAT {pct}% — Unchanged"
    return "soft", f"🔴 DOWN {pct}% — Inside the watch band"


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


def _iter_positions(holdings):
    if isinstance(holdings, dict):
        for symbol, data in holdings.items():
            yield symbol, data
        return
    if isinstance(holdings, (list, tuple)):
        for item in holdings:
            if isinstance(item, dict) and "symbol" in item:
                data = {key: value for key, value in item.items() if key != "symbol"}
                yield item["symbol"], data
            else:
                yield None, item
        return
    raise ThresholdError("holdings must be a dict or a list")


def _suppress_sets(suppress):
    symbols = set()
    keys = set()
    for item in suppress or ():
        if isinstance(item, tuple) and len(item) == 2:
            keys.add((str(item[0]).strip().upper(), item[1]))
        else:
            symbols.add(str(item).strip().upper())
    return symbols, keys


def build_alerts(holdings, prices: dict, up=None, down=None, suppress=None, environ: dict | None = None) -> dict:
    if not isinstance(prices, dict):
        raise ThresholdError("prices must be a dict")
    resolved_up, resolved_down = resolve_thresholds(up, down, environ)
    suppress_symbols, suppress_keys = _suppress_sets(suppress)
    rows = []
    errors = []
    suppressed = []
    seen = set()
    for symbol, data in _iter_positions(holdings):
        try:
            cleaned = normalize_symbol(symbol)
        except QuoteError as exc:
            errors.append({"symbol": symbol, "error": str(exc)})
            continue
        if cleaned in seen:
            errors.append({"symbol": cleaned, "error": "duplicate symbol"})
            continue
        seen.add(cleaned)
        if not isinstance(data, dict):
            errors.append({"symbol": cleaned, "error": "holding must be a dict"})
            continue
        if "buy_price" not in data or data.get("buy_price") is None:
            errors.append({"symbol": cleaned, "error": "cost unknown"})
            continue
        try:
            buy = float(data["buy_price"])
        except (TypeError, ValueError):
            errors.append({"symbol": cleaned, "error": "buy_price must be a number"})
            continue
        if buy <= 0:
            errors.append({"symbol": cleaned, "error": "buy_price must be positive"})
            continue
        raw_price = prices.get(symbol, prices.get(cleaned))
        if raw_price is None:
            errors.append({"symbol": cleaned, "error": "no price"})
            continue
        try:
            row = evaluate_position(cleaned, data["buy_price"], raw_price, resolved_up, resolved_down)
        except (TypeError, ValueError) as exc:
            errors.append({"symbol": cleaned, "error": str(exc)})
            continue
        if cleaned in suppress_symbols or (cleaned, row["category"]) in suppress_keys:
            suppressed.append(cleaned)
            continue
        rows.append(row)

    buckets = {name: [] for name in ("gainer", "watch", "steady", "flat", "soft")}
    for row in rows:
        buckets[row["category"]].append(row["symbol"])
    alerts = [row for row in rows if row["category"] in ALERT_CATEGORIES]
    return {
        "rows": rows,
        "alerts": alerts,
        "informational": [row for row in rows if row["category"] not in ALERT_CATEGORIES],
        "errors": errors,
        "suppressed": suppressed,
        "buckets": buckets,
        "up": resolved_up,
        "down": resolved_down,
    }


def render_alerts(report: dict) -> str:
    lines = [
        "=" * 50,
        "           PRICE ALERTS",
        "=" * 50,
        f"Thresholds: alert at +{report['up']:g}% or {report['down']:g}%",
    ]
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
        lines.append("🚀 Big Gainers:  " + ", ".join(dict.fromkeys(buckets["gainer"])))
    if buckets["watch"]:
        lines.append("⚠️  Watch List:   " + ", ".join(dict.fromkeys(buckets["watch"])))
    if buckets["steady"]:
        lines.append("🟢 Holding Steady: " + ", ".join(dict.fromkeys(buckets["steady"])))
    within = buckets["flat"] + buckets["soft"]
    if within:
        lines.append("Within range: " + ", ".join(dict.fromkeys(within)))
    if report.get("suppressed"):
        lines.append("Already reported: " + ", ".join(dict.fromkeys(report["suppressed"])))
    if not buckets["gainer"] and not buckets["watch"]:
        lines.append("✅ All positions within normal range")
    lines.append("=" * 50)
    return "\n".join(lines)


def collect_prices(holdings, fetcher=fetch_last_price) -> dict:
    prices = {}
    for symbol, _data in _iter_positions(holdings):
        try:
            cleaned = normalize_symbol(symbol)
        except QuoteError:
            continue
        try:
            prices[cleaned] = fetcher(cleaned)
        except QuoteError:
            prices[cleaned] = None
    return prices


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Price alerts against buy price", exit_on_error=False)
    parser.add_argument("--up", type=float, default=None)
    parser.add_argument("--down", type=float, default=None)
    parser.add_argument("--holdings", default=None, help="Path to the local holdings JSON file")
    return parser


def main(holdings=None, prices: dict | None = None, fetcher=fetch_last_price, argv=(), environ: dict | None = None) -> int:
    use_env = environ if environ is not None else (os.environ if argv is None else None)
    try:
        args = _parser().parse_args(None if argv is None else list(argv))
    except (argparse.ArgumentError, SystemExit) as exc:
        print(exc, file=sys.stderr)
        return 2
    try:
        if holdings is None:
            holdings = load_book(args.holdings, use_env)["portfolio"]
        if prices is None:
            prices = collect_prices(holdings, fetcher)
        report = build_alerts(holdings, prices, up=args.up, down=args.down, environ=use_env)
    except HoldingsError as exc:
        print(exc)
        return 1
    except ThresholdError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (TypeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(render_alerts(report))
    if holdings and not report["rows"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
