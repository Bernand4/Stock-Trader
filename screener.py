"""Covered-call screen for current holdings.

A position is eligible at 100 shares. The suggested strike is 10% above the
price, and the premium estimate is 2% of the share price, rounded per share
before multiplying out to the contract.
"""

from __future__ import annotations

from portfolio import MIN_SHARES_FOR_CALL, portfolio
from quotes import QuoteError, fetch_last_price

STRIKE_BUFFER = 1.10
PREMIUM_RATE = 0.02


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


def screen_holdings(holdings: dict, prices: dict, **criteria) -> dict:
    eligible = []
    ineligible = []
    errors = []
    for symbol, data in holdings.items():
        if symbol not in prices or prices[symbol] is None:
            errors.append({"symbol": symbol, "error": "no price"})
            continue
        try:
            row = covered_call_for(symbol, data["shares"], prices[symbol], **criteria)
        except (KeyError, TypeError, ValueError) as exc:
            errors.append({"symbol": symbol, "error": str(exc)})
            continue
        (eligible if row["eligible"] else ineligible).append(row)
    return {"eligible": eligible, "ineligible": ineligible, "errors": errors}


def _shares_text(shares: float) -> str:
    return f"{shares:g}"


def render_screener(result: dict) -> str:
    lines = ["=" * 45, "      COVERED CALL SCREENER", "=" * 45]
    shown = result["eligible"] + result["ineligible"]
    for row in shown:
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
            lines.append(
                "  Status:           ❌ Not eligible — need "
                f"{_shares_text(row['shares_needed'])} more shares"
            )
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
        lines.append("Errors: " + ", ".join(error["symbol"] for error in result["errors"]))
    lines.append("=" * 45)
    return "\n".join(lines)


def collect_prices(holdings: dict, fetcher=fetch_last_price) -> dict:
    prices = {}
    for symbol in holdings:
        try:
            prices[symbol] = fetcher(symbol)
        except QuoteError:
            prices[symbol] = None
    return prices


def main(holdings: dict | None = None, prices: dict | None = None, fetcher=fetch_last_price, **criteria) -> int:
    holdings = portfolio if holdings is None else holdings
    try:
        if prices is None:
            prices = collect_prices(holdings, fetcher)
        result = screen_holdings(holdings, prices, **criteria)
    except (TypeError, ValueError) as exc:
        print(exc)
        return 1
    print(render_screener(result))
    return 1 if result["errors"] and not (result["eligible"] or result["ineligible"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
