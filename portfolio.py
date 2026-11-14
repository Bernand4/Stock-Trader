"""Holdings for Bernie's two accounts.

``roth_ira`` and ``brokerage`` are the books of record. ``portfolio`` is the
combined view the other scripts import: one row per symbol. A symbol held in
both accounts is merged with a share-weighted average cost and dividend.
"""

from __future__ import annotations

# ROTH IRA HOLDINGS
roth_ira = {
    "SCHD": {"shares": 186.14, "buy_price": 27.08, "annual_div": 1.12},
    "VZ": {"shares": 100, "buy_price": 47.13, "annual_div": 2.66},
    "NVDA": {"shares": 12, "buy_price": 217.64, "annual_div": 0.016},
    "CIFR": {"shares": 25, "buy_price": 22.94, "annual_div": 0.00},
}

# BROKERAGE HOLDINGS
brokerage = {
    "XOM": {"shares": 28.6, "buy_price": 123.44, "annual_div": 3.96},
    "CBAS": {"shares": 5, "buy_price": 241.00, "annual_div": 0.00},
    "WDC": {"shares": 4, "buy_price": 420.10, "annual_div": 0.00},
}

# TRADE HISTORY
trades = [
    {"date": "2026-03-16", "type": "BUY", "stock": "DHT", "shares": 100, "price": 17.10, "account": "Roth IRA"},
    {"date": "2026-03-16", "type": "SELL", "stock": "USAR", "shares": 60, "price": 20.01, "account": "Roth IRA"},
    {"date": "2026-04-09", "type": "SELL", "stock": "OXY", "shares": 73.73, "price": 57.02, "account": "Roth IRA"},
    {"date": "2026-04-09", "type": "SELL", "stock": "XOM", "shares": 20, "price": 151.15, "account": "Roth IRA"},
    {"date": "2026-04-09", "type": "BUY", "stock": "DOW", "shares": 40, "price": 37.77, "account": "Roth IRA"},
    {"date": "2026-04-17", "type": "BUY", "stock": "VSNT", "shares": 25, "price": 41.20, "account": "Brokerage"},
    {"date": "2026-04-20", "type": "BUY", "stock": "SCHD", "shares": 33, "price": 30.84, "account": "Roth IRA"},
    {"date": "2026-04-29", "type": "BUY", "stock": "WDC", "shares": 4, "price": 420.10, "account": "Brokerage"},
    {"date": "2026-05-07", "type": "BUY", "stock": "POET", "shares": 50, "price": 15.19, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "BUY", "stock": "POET", "shares": 50, "price": 8.10, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "SELL", "stock": "POET", "shares": 50, "price": 8.28, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "SELL", "stock": "POET", "shares": 50, "price": 9.18, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "SELL", "stock": "DHT", "shares": 100, "price": 18.87, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "SELL", "stock": "DOW", "shares": 80, "price": 37.55, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "SELL", "stock": "JEDI", "shares": 120, "price": 28.13, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "SELL", "stock": "JEDI", "shares": 0.003, "price": 28.24, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "SELL", "stock": "XLE", "shares": 12.3, "price": 57.51, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "BUY", "stock": "VZ", "shares": 100, "price": 47.13, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "BUY", "stock": "INOD", "shares": 10, "price": 82.21, "account": "Roth IRA"},
    {"date": "2026-05-07", "type": "BUY", "stock": "INOD", "shares": 10, "price": 95.65, "account": "Roth IRA"},
    {"date": "2026-05-11", "type": "BUY", "stock": "AAOI", "shares": 8, "price": 166.80, "account": "Roth IRA"},
    {"date": "2026-05-11", "type": "SELL", "stock": "AAOI", "shares": 8, "price": 163.82, "account": "Roth IRA"},
    {"date": "2026-05-12", "type": "SELL", "stock": "VSNT", "shares": 45.5, "price": 39.83, "account": "Brokerage"},
    {"date": "2026-05-13", "type": "SELL", "stock": "INOD", "shares": 20, "price": 102.93, "account": "Roth IRA"},
    {"date": "2026-05-20", "type": "BUY", "stock": "NVDA", "shares": 6, "price": 211.27, "account": "Roth IRA"},
    {"date": "2026-05-21", "type": "SELL", "stock": "AXTI", "shares": 20, "price": 120.35, "account": "Roth IRA"},
    {"date": "2026-05-26", "type": "BUY", "stock": "CBAS", "shares": 5, "price": 241.00, "account": "Brokerage"},
    {"date": "2026-05-27", "type": "BUY", "stock": "NVDA", "shares": 6, "price": 224.00, "account": "Roth IRA"},
    {"date": "2026-05-27", "type": "BUY", "stock": "CIFR", "shares": 25, "price": 22.94, "account": "Roth IRA"},
]

MONTHLY_DIVIDEND_GOAL = 25.00
MIN_SHARES_FOR_CALL = 100

ACCOUNTS = {
    "Roth IRA": roth_ira,
    "Individual TOD Brokerage": brokerage,
}

HOLDING_FIELDS = ("shares", "buy_price", "annual_div")


def percent_change(current_price, buy_price) -> float:
    """Percent move from cost, rounded to cents. Zero cost is rejected."""
    try:
        buy = float(buy_price)
        current = float(current_price)
    except (TypeError, ValueError) as exc:
        raise ValueError("price and buy_price must be numbers") from exc
    if buy == 0:
        raise ValueError("buy_price must be non-zero")
    if buy < 0:
        raise ValueError("buy_price must be positive")
    return round(((current - buy) / buy) * 100, 2)


def combine_holdings(accounts: dict | None = None) -> dict:
    """Merge account books into one symbol -> holding map.

    Values that are not merged keep the original share, cost, and dividend
    numbers so display stays identical to the account books.
    """
    accounts = ACCOUNTS if accounts is None else accounts
    if not isinstance(accounts, dict):
        raise TypeError("accounts must be a dict of name -> holdings")

    combined: dict = {}
    for account_name, holdings in accounts.items():
        if not isinstance(holdings, dict):
            raise TypeError(f"{account_name} holdings must be a dict")
        for symbol, data in holdings.items():
            if not isinstance(symbol, str) or not symbol.strip():
                raise ValueError(f"Invalid symbol in {account_name}: {symbol!r}")
            if not isinstance(data, dict):
                raise TypeError(f"{symbol} holding must be a dict")
            missing = [field for field in HOLDING_FIELDS if field not in data]
            if missing:
                raise KeyError(f"{symbol} missing {', '.join(missing)}")

            key = symbol.strip().upper()
            shares = float(data["shares"])
            buy = float(data["buy_price"])
            dividend = float(data["annual_div"])
            if key not in combined:
                combined[key] = {
                    "shares": data["shares"],
                    "buy_price": data["buy_price"],
                    "annual_div": data["annual_div"],
                    "accounts": [account_name],
                }
                continue

            previous = combined[key]
            previous_shares = float(previous["shares"])
            total_shares = previous_shares + shares
            if total_shares == 0:
                average_buy = buy
                average_dividend = dividend
            else:
                average_buy = (
                    float(previous["buy_price"]) * previous_shares + buy * shares
                ) / total_shares
                average_dividend = (
                    float(previous["annual_div"]) * previous_shares + dividend * shares
                ) / total_shares
            previous["shares"] = total_shares
            previous["buy_price"] = average_buy
            previous["annual_div"] = average_dividend
            if account_name not in previous["accounts"]:
                previous["accounts"].append(account_name)
    return combined


portfolio = combine_holdings()


def render_book(accounts: dict | None = None) -> str:
    accounts = ACCOUNTS if accounts is None else accounts
    lines = ["HOLDINGS", "=" * 45]
    for account_name, holdings in accounts.items():
        lines.append("")
        lines.append(account_name)
        lines.append("-" * 45)
        if not holdings:
            lines.append("  (no positions)")
            continue
        for symbol, data in holdings.items():
            lines.append(
                f"  {symbol:<6} {data['shares']} shares @ ${data['buy_price']}  "
                f"div ${data['annual_div']}/yr"
            )
    lines.append("")
    lines.append(f"Symbols: {len(combine_holdings(accounts))}")
    lines.append(f"Monthly dividend goal: ${MONTHLY_DIVIDEND_GOAL:.2f}")
    lines.append(f"Covered call minimum: {MIN_SHARES_FOR_CALL:g} shares")
    return "\n".join(lines)


def main() -> int:
    print(render_book())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
