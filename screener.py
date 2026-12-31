"""Covered-call screen.

A name passes when it meets every active rule. The defaults are the original
ones: 100 shares, a strike 10% above the price, and a premium estimate of 2%
of the share price (rounded per share, then multiplied out to the contract).
Optional rules reject a low price or a low stored dividend. Flags and
environment variables override the defaults; arguments passed to
``screen_holdings`` win over both.
"""

from __future__ import annotations

import argparse
import os
import sys

from portfolio import HoldingsError, MIN_SHARES_FOR_CALL, load_book, portfolio
from quotes import QuoteError, fetch_last_price, normalize_symbol

STRIKE_BUFFER = 1.10
PREMIUM_RATE = 0.02

DEFAULT_CRITERIA = {
    "min_shares": float(MIN_SHARES_FOR_CALL),
    "strike_buffer": STRIKE_BUFFER,
    "premium_rate": PREMIUM_RATE,
    "min_price": None,
    "min_annual_dividend": None,
}

ENV_CRITERIA = {
    "SCREEN_MIN_SHARES": "min_shares",
    "SCREEN_STRIKE_BUFFER": "strike_buffer",
    "SCREEN_PREMIUM_RATE": "premium_rate",
    "SCREEN_MIN_PRICE": "min_price",
    "SCREEN_MIN_ANNUAL_DIVIDEND": "min_annual_dividend",
}


class CriteriaError(ValueError):
    """A screening rule is missing or out of range."""


def _as_float(value, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CriteriaError(f"{label} must be a number") from exc
    if number != number:
        raise CriteriaError(f"{label} must be a number")
    return number


def validate_criteria(criteria: dict) -> dict:
    if criteria["min_shares"] <= 0:
        raise CriteriaError("min_shares must be positive")
    if criteria["strike_buffer"] <= 0:
        raise CriteriaError("strike_buffer must be positive")
    if criteria["premium_rate"] < 0 or criteria["premium_rate"] > 1:
        raise CriteriaError("premium_rate must be between 0 and 1")
    if criteria["min_price"] is not None and criteria["min_price"] < 0:
        raise CriteriaError("min_price must be non-negative")
    if criteria["min_annual_dividend"] is not None and criteria["min_annual_dividend"] < 0:
        raise CriteriaError("min_annual_dividend must be non-negative")
    return criteria


def resolve_criteria(overrides: dict | None = None, environ: dict | None = None) -> dict:
    """Defaults, then environment, then explicit overrides."""
    criteria = dict(DEFAULT_CRITERIA)
    if environ is not None:
        for env_name, key in ENV_CRITERIA.items():
            raw = environ.get(env_name)
            if raw is None or str(raw).strip() == "":
                continue
            criteria[key] = _as_float(raw, env_name)
    if overrides:
        for key, value in overrides.items():
            if key not in DEFAULT_CRITERIA:
                raise CriteriaError(f"unknown criterion: {key}")
            if value is None:
                continue
            criteria[key] = _as_float(value, key)
    return validate_criteria(criteria)


def covered_call_for(
    symbol: str,
    shares,
    current_price,
    *,
    min_shares: float = MIN_SHARES_FOR_CALL,
    strike_buffer: float = STRIKE_BUFFER,
    premium_rate: float = PREMIUM_RATE,
) -> dict:
    shares = float(shares)
    price = round(float(current_price), 2)
    if shares < 0:
        raise ValueError(f"{symbol} shares must be non-negative")
    if price <= 0:
        raise ValueError(f"{symbol} price must be positive")
    if min_shares <= 0:
        raise ValueError("min_shares must be positive")

    eligible = shares >= min_shares
    contracts = int(shares // 100) if eligible else 0
    result = {
        "symbol": symbol,
        "shares": shares,
        "current_price": price,
        "eligible": eligible,
        "contracts": contracts,
        "shares_needed": 0.0 if eligible else round(min_shares - shares, 2),
    }
    if eligible:
        est_premium = round(price * premium_rate, 2)
        result["suggested_strike"] = round(price * strike_buffer, 2)
        result["est_premium"] = est_premium
        result["est_income"] = round(est_premium * 100 * contracts, 2)
    return result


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
    raise CriteriaError("holdings must be a dict or a list")


def _lookup_price(prices, symbol, cleaned):
    if not isinstance(prices, dict):
        raise CriteriaError("prices must be a dict")
    if symbol in prices:
        return prices[symbol]
    return prices.get(cleaned)


def screen_holdings(holdings, prices: dict, environ: dict | None = None, **overrides) -> dict:
    criteria = resolve_criteria(overrides, environ)
    eligible = []
    ineligible = []
    errors = []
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
        if "shares" not in data:
            errors.append({"symbol": cleaned, "error": "missing shares"})
            continue
        try:
            shares = float(data["shares"])
        except (TypeError, ValueError):
            errors.append({"symbol": cleaned, "error": "shares must be a number"})
            continue
        if shares < 0:
            errors.append({"symbol": cleaned, "error": "shares must be non-negative"})
            continue

        annual_div = data.get("annual_div")
        if criteria["min_annual_dividend"] is not None:
            if annual_div is None:
                errors.append({"symbol": cleaned, "error": "missing annual_div"})
                continue
            try:
                annual_div = float(annual_div)
            except (TypeError, ValueError):
                errors.append({"symbol": cleaned, "error": "annual_div must be a number"})
                continue
            if annual_div < 0:
                errors.append({"symbol": cleaned, "error": "annual_div must be non-negative"})
                continue

        raw_price = _lookup_price(prices, symbol, cleaned)
        if raw_price is None:
            errors.append({"symbol": cleaned, "error": "no price"})
            continue
        try:
            row = covered_call_for(
                cleaned,
                shares,
                raw_price,
                min_shares=criteria["min_shares"],
                strike_buffer=criteria["strike_buffer"],
                premium_rate=criteria["premium_rate"],
            )
        except (TypeError, ValueError) as exc:
            errors.append({"symbol": cleaned, "error": str(exc)})
            continue

        reasons = []
        if not row["eligible"]:
            reasons.append(f"need {_shares_text(row['shares_needed'])} more shares")
        if criteria["min_price"] is not None and row["current_price"] < criteria["min_price"]:
            reasons.append(f"price ${row['current_price']:.2f} is below ${criteria['min_price']:.2f}")
        if criteria["min_annual_dividend"] is not None and annual_div < criteria["min_annual_dividend"]:
            reasons.append(
                f"annual dividend ${float(annual_div):.2f} is below ${criteria['min_annual_dividend']:.2f}"
            )
        row["share_eligible"] = row["eligible"]
        row["reasons"] = reasons
        row["eligible"] = not reasons
        (eligible if row["eligible"] else ineligible).append(row)
    return {"eligible": eligible, "ineligible": ineligible, "errors": errors, "criteria": criteria}


def _shares_text(shares: float) -> str:
    return f"{float(shares):g}"


def format_criteria(criteria: dict) -> str:
    parts = [
        f"min shares {criteria['min_shares']:g}",
        f"strike buffer {criteria['strike_buffer']:g}",
        f"premium rate {criteria['premium_rate'] * 100:g}%",
    ]
    if criteria["min_price"] is not None:
        parts.append(f"min price ${criteria['min_price']:g}")
    if criteria["min_annual_dividend"] is not None:
        parts.append(f"min annual dividend ${criteria['min_annual_dividend']:g}")
    return "Criteria: " + ", ".join(parts)


def render_screener(result: dict) -> str:
    lines = ["=" * 45, "      COVERED CALL SCREENER", "=" * 45]
    if "criteria" in result:
        lines.append(format_criteria(result["criteria"]))
    for row in result["eligible"] + result["ineligible"]:
        lines.extend(
            [
                "",
                str(row["symbol"]),
                f"  Current Price:   ${row['current_price']}",
                f"  Shares Owned:    {_shares_text(row['shares'])}",
            ]
        )
        if row["eligible"]:
            lines.extend(
                [
                    f"  Status:           ✅ Eligible — {row['contracts']} contract(s)",
                    f"  Suggested Strike: ${row['suggested_strike']}",
                    f"  Est. Premium:     ${row['est_premium']}",
                    f"  Est. Income:      ${row['est_income']}",
                ]
            )
        else:
            lines.append("  Status:           ❌ Not eligible — " + "; ".join(row["reasons"]))
    for error in result["errors"]:
        lines.extend(["", str(error["symbol"]), f"  Status:           ❌ {error['error']}"])
    lines.extend(
        [
            "",
            "=" * 45,
            f"Eligible: {len(result['eligible'])} | Not eligible: {len(result['ineligible'])}",
        ]
    )
    if result["eligible"]:
        lines.append("Eligible: " + ", ".join(row["symbol"] for row in result["eligible"]))
    if result["errors"]:
        lines.append("Errors: " + ", ".join(str(error["symbol"]) for error in result["errors"]))
    lines.append("=" * 45)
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
    parser = argparse.ArgumentParser(description="Covered call screener", exit_on_error=False)
    parser.add_argument("--min-shares", type=float, default=None)
    parser.add_argument("--strike-buffer", type=float, default=None)
    parser.add_argument("--premium-rate", type=float, default=None)
    parser.add_argument("--min-price", type=float, default=None)
    parser.add_argument("--min-annual-dividend", type=float, default=None)
    parser.add_argument("--holdings", default=None, help="Path to the local holdings JSON file")
    return parser


def _cli_overrides(args) -> dict:
    return {
        "min_shares": args.min_shares,
        "strike_buffer": args.strike_buffer,
        "premium_rate": args.premium_rate,
        "min_price": args.min_price,
        "min_annual_dividend": args.min_annual_dividend,
    }


def main(
    holdings=None,
    prices: dict | None = None,
    fetcher=fetch_last_price,
    argv=(),
    environ: dict | None = None,
    **criteria,
) -> int:
    use_env = environ if environ is not None else (os.environ if argv is None else None)
    try:
        args = _parser().parse_args(None if argv is None else list(argv))
    except (argparse.ArgumentError, SystemExit) as exc:
        print(exc, file=sys.stderr)
        return 2
    chosen = _cli_overrides(args)
    chosen.update(criteria)
    try:
        if holdings is None:
            holdings = load_book(args.holdings, use_env)["portfolio"]
        if prices is None:
            prices = collect_prices(holdings, fetcher)
        result = screen_holdings(holdings, prices, environ=use_env, **chosen)
    except HoldingsError as exc:
        print(exc, file=sys.stderr)
        return 1
    except CriteriaError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (TypeError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(render_screener(result))
    if result["errors"] and not (result["eligible"] or result["ineligible"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
