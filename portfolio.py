"""Holdings loader.

Real positions are not stored in this repository. Scripts load a local JSON
file at runtime. Importing this module does not read that file, so a missing
file does not crash an import. ``portfolio`` is both accounts combined.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Iterator, Mapping
from pathlib import Path

MONTHLY_DIVIDEND_GOAL = 25.00
MIN_SHARES_FOR_CALL = 100

DEFAULT_HOLDINGS_PATH = "/workspace/markets/holdings/holdings.json"
ENV_HOLDINGS = "STOCK_TRADER_HOLDINGS"
LOCAL_HOLDINGS_NAME = "holdings.local.json"
HOLDING_FIELDS = ("shares", "buy_price", "annual_div")
TRADE_FIELDS = ("date", "type", "stock", "shares", "price")
ALLOWED_TOP_LEVEL = ("accounts", "cash", "trades", "as_of", "source")
ALLOWED_HOLDING_FIELDS = ("shares", "buy_price", "annual_div")

_BOOK = None
_BOOK_KEY = None


class HoldingsError(Exception):
    """The holdings file is missing or invalid. The message names the problem."""


def missing_holdings_message(looked_at: list[str]) -> str:
    lines = [
        "Holdings file not found. Real positions are not stored in this repository.",
        "Looked at:",
    ]
    lines.extend(f"  {item}" for item in looked_at)
    lines.extend(
        [
            f"Set {ENV_HOLDINGS} to your local JSON file, or pass --holdings PATH.",
            f"Default path: {DEFAULT_HOLDINGS_PATH}",
            "Holdings were not invented.",
        ]
    )
    return "\n".join(lines)


def resolve_holdings_path(cli_path: str | None = None, environ: dict | None = None) -> tuple[str, list[str]]:
    """CLI path, then ``STOCK_TRADER_HOLDINGS``, then the default path.

    Returns ``(chosen_path, looked_at)``. ``looked_at`` names every place
    that was considered, in order, so a missing file can say where it looked.
    """
    env = os.environ if environ is None else environ
    looked_at = []
    if cli_path is not None and str(cli_path).strip() != "":
        chosen = str(cli_path).strip()
        looked_at.append(f"CLI --holdings: {chosen}")
        return chosen, looked_at
    looked_at.append("CLI --holdings: (not set)")

    raw = env.get(ENV_HOLDINGS) if env is not None else None
    if raw is not None and str(raw).strip() != "":
        chosen = str(raw).strip()
        looked_at.append(f"{ENV_HOLDINGS}: {chosen}")
        return chosen, looked_at
    looked_at.append(f"{ENV_HOLDINGS}: (unset)")
    looked_at.append(f"default: {DEFAULT_HOLDINGS_PATH}")
    return DEFAULT_HOLDINGS_PATH, looked_at


def _fail(field: str, detail: str) -> None:
    raise HoldingsError(f"Invalid holdings file: {field}: {detail}")


def _as_number(value, field: str, *, allow_null: bool = False):
    if value is None:
        if allow_null:
            return None
        _fail(field, "must be a number")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(field, f"must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        _fail(field, "must be a finite number")
    return number


def _as_text(value, field: str) -> str:
    if not isinstance(value, str):
        _fail(field, f"must be text, got {type(value).__name__}")
    text = value.strip()
    if not text:
        _fail(field, "must be non-empty text")
    return text


def _validate_holding(symbol, data, account: str) -> dict:
    prefix = f"accounts.{account}.{symbol}"
    if not isinstance(symbol, str) or not symbol.strip():
        _fail(f"accounts.{account}", f"invalid symbol {symbol!r}")
    cleaned = symbol.strip().upper()
    if not isinstance(data, dict):
        _fail(prefix, "holding must be an object")
    extra = [key for key in data if key not in ALLOWED_HOLDING_FIELDS]
    if extra:
        _fail(prefix, f"unknown field {extra[0]}")
    if "shares" not in data:
        _fail(f"{prefix}.shares", "missing")
    shares = _as_number(data["shares"], f"{prefix}.shares")
    if shares < 0:
        _fail(f"{prefix}.shares", "must be non-negative")
    buy = None
    if "buy_price" in data:
        buy = _as_number(data["buy_price"], f"{prefix}.buy_price", allow_null=True)
        if buy is not None and buy <= 0:
            _fail(f"{prefix}.buy_price", "must be positive when cost is known")
    annual = None
    if "annual_div" in data and data["annual_div"] is not None:
        annual = _as_number(data["annual_div"], f"{prefix}.annual_div", allow_null=True)
        if annual is not None and annual < 0:
            _fail(f"{prefix}.annual_div", "must be non-negative")
    return {"shares": data["shares"], "buy_price": buy, "annual_div": annual, "symbol": cleaned}


def _validate_trade(trade, index: int) -> dict:
    prefix = f"trades[{index}]"
    if not isinstance(trade, dict):
        _fail(prefix, "trade must be an object")
    for field in TRADE_FIELDS:
        if field not in trade:
            _fail(f"{prefix}.{field}", "missing")
    date = _as_text(trade["date"], f"{prefix}.date")
    kind = _as_text(str(trade["type"]), f"{prefix}.type")
    stock = _as_text(str(trade["stock"]), f"{prefix}.stock").upper()
    shares = _as_number(trade["shares"], f"{prefix}.shares")
    price = _as_number(trade["price"], f"{prefix}.price")
    if shares < 0 or price < 0:
        _fail(prefix, "shares and price must be non-negative")
    row = {
        "date": date,
        "type": kind,
        "stock": stock,
        "shares": trade["shares"],
        "price": trade["price"],
    }
    if "account" in trade and trade["account"] is not None:
        row["account"] = _as_text(str(trade["account"]), f"{prefix}.account")
    return row


def validate_holdings_document(payload) -> dict:
    """Return a normalized book, or raise ``HoldingsError`` naming the bad field."""
    if not isinstance(payload, dict):
        _fail("root", "must be a JSON object")
    extra = [key for key in payload if key not in ALLOWED_TOP_LEVEL]
    if extra:
        _fail(extra[0], "unknown top-level field")
    if "accounts" not in payload:
        _fail("accounts", "missing")
    accounts_raw = payload["accounts"]
    if not isinstance(accounts_raw, dict):
        _fail("accounts", "must be an object of account name -> holdings")
    if not accounts_raw:
        _fail("accounts", "must name at least one account")
    if "as_of" not in payload:
        _fail("as_of", "missing")
    if "source" not in payload:
        _fail("source", "missing")
    as_of = _as_text(payload["as_of"], "as_of")
    source = _as_text(payload["source"], "source")

    accounts = {}
    for name, holdings in accounts_raw.items():
        if not isinstance(name, str) or not name.strip():
            _fail("accounts", f"invalid account name {name!r}")
        account = name.strip()
        if not isinstance(holdings, dict):
            _fail(f"accounts.{account}", "must be an object of symbol -> holding")
        book = {}
        for symbol, data in holdings.items():
            row = _validate_holding(symbol, data, account)
            key = row.pop("symbol")
            if key in book:
                _fail(f"accounts.{account}.{key}", "duplicate symbol")
            book[key] = row
        accounts[account] = book

    cash = {}
    if "cash" in payload and payload["cash"] is not None:
        if not isinstance(payload["cash"], dict):
            _fail("cash", "must be an object of account name -> cash")
        for name, amount in payload["cash"].items():
            if not isinstance(name, str) or not name.strip():
                _fail("cash", f"invalid account name {name!r}")
            cash[name.strip()] = _as_number(amount, f"cash.{name.strip()}")

    trades = []
    if "trades" in payload and payload["trades"] is not None:
        if not isinstance(payload["trades"], list):
            _fail("trades", "must be a list")
        trades = [_validate_trade(trade, index) for index, trade in enumerate(payload["trades"])]

    return {
        "accounts": accounts,
        "cash": cash,
        "trades": trades,
        "as_of": as_of,
        "source": source,
        "portfolio": combine_holdings(accounts),
    }


def load_holdings_file(path: str) -> dict:
    file_path = Path(path)
    if not file_path.is_file():
        raise HoldingsError(missing_holdings_message([f"path: {path}"]))
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HoldingsError(f"Could not read holdings file {path}: {exc}") from exc
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HoldingsError(f"Invalid holdings file: JSON: {exc.msg} (line {exc.lineno})") from exc
    book = validate_holdings_document(payload)
    book["path"] = str(file_path)
    return book


def load_book(cli_path: str | None = None, environ: dict | None = None, *, reload: bool = False) -> dict:
    """Load and cache the holdings book. Raises ``HoldingsError`` when missing or invalid."""
    global _BOOK, _BOOK_KEY
    path, looked_at = resolve_holdings_path(cli_path, environ)
    key = (path, cli_path, None if environ is None else id(environ))
    if not reload and _BOOK is not None and _BOOK_KEY == path:
        return _BOOK
    if not Path(path).is_file():
        raise HoldingsError(missing_holdings_message(looked_at))
    book = load_holdings_file(path)
    book["looked_at"] = looked_at
    _BOOK = book
    _BOOK_KEY = path
    return book


def reset_holdings_cache() -> None:
    global _BOOK, _BOOK_KEY
    _BOOK = None
    _BOOK_KEY = None


def require_book(cli_path: str | None = None, environ: dict | None = None) -> dict:
    return load_book(cli_path, environ)


class _LazyMapping(Mapping):
    """Loads one mapping from the holdings file on first use."""

    def __init__(self, field: str):
        self._field = field

    def _data(self):
        return load_book()[self._field]

    def __getitem__(self, key):
        return self._data()[key]

    def __iter__(self) -> Iterator:
        return iter(self._data())

    def __len__(self) -> int:
        return len(self._data())

    def __repr__(self) -> str:
        try:
            return repr(dict(self._data()))
        except HoldingsError:
            return f"<unloaded {self._field}>"


class _LazyList:
    """Loads the trades list from the holdings file on first use."""

    def _data(self):
        return load_book()["trades"]

    def __iter__(self):
        return iter(self._data())

    def __len__(self):
        return len(self._data())

    def __getitem__(self, index):
        return self._data()[index]

    def __repr__(self) -> str:
        try:
            return repr(list(self._data()))
        except HoldingsError:
            return "<unloaded trades>"


ACCOUNTS = _LazyMapping("accounts")
portfolio = _LazyMapping("portfolio")
trades = _LazyList()
cash = _LazyMapping("cash")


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
    numbers so display stays identical to the account books. A null cost or
    dividend stays unknown; it is not filled in.
    """
    accounts = ACCOUNTS if accounts is None else accounts
    if not isinstance(accounts, Mapping):
        raise TypeError("accounts must be a dict of name -> holdings")

    combined: dict = {}
    for account_name, holdings in accounts.items():
        if not isinstance(holdings, Mapping):
            raise TypeError(f"{account_name} holdings must be a dict")
        for symbol, data in holdings.items():
            if not isinstance(symbol, str) or not symbol.strip():
                raise ValueError(f"Invalid symbol in {account_name}: {symbol!r}")
            if not isinstance(data, dict):
                raise TypeError(f"{symbol} holding must be a dict")
            if "shares" not in data:
                raise KeyError(f"{symbol} missing shares")

            key = symbol.strip().upper()
            shares = float(data["shares"])
            buy = data.get("buy_price")
            dividend = data.get("annual_div")
            if key not in combined:
                combined[key] = {
                    "shares": data["shares"],
                    "buy_price": buy,
                    "annual_div": dividend,
                    "accounts": [account_name],
                }
                continue

            previous = combined[key]
            previous_shares = float(previous["shares"])
            total_shares = previous_shares + shares
            if previous["buy_price"] is None or buy is None:
                average_buy = None
            elif total_shares == 0:
                average_buy = float(buy)
            else:
                average_buy = (
                    float(previous["buy_price"]) * previous_shares + float(buy) * shares
                ) / total_shares
            if previous["annual_div"] is None or dividend is None:
                average_dividend = None
            elif total_shares == 0:
                average_dividend = float(dividend)
            else:
                average_dividend = (
                    float(previous["annual_div"]) * previous_shares + float(dividend) * shares
                ) / total_shares
            previous["shares"] = total_shares
            previous["buy_price"] = average_buy
            previous["annual_div"] = average_dividend
            if account_name not in previous["accounts"]:
                previous["accounts"].append(account_name)
    return combined


def render_book(accounts: dict | None = None, cash_map: dict | None = None, as_of=None, source=None) -> str:
    if accounts is None:
        book = load_book()
        accounts = book["accounts"]
        cash_map = book["cash"] if cash_map is None else cash_map
        as_of = book["as_of"] if as_of is None else as_of
        source = book["source"] if source is None else source
    lines = ["HOLDINGS", "=" * 45]
    if as_of or source:
        lines.append(f"As of: {as_of or 'unknown'}")
        lines.append(f"Source: {source or 'unknown'}")
    for account_name, holdings in accounts.items():
        lines.append("")
        lines.append(account_name)
        lines.append("-" * 45)
        if cash_map and account_name in cash_map:
            lines.append(f"  Cash: ${float(cash_map[account_name]):,.2f}")
        if not holdings:
            lines.append("  (no positions)")
            continue
        for symbol, data in holdings.items():
            buy = data.get("buy_price")
            dividend = data.get("annual_div")
            buy_text = "cost unknown" if buy is None else f"${buy}"
            div_text = "div unknown" if dividend is None else f"div ${dividend}/yr"
            lines.append(f"  {symbol:<6} {data['shares']} shares @ {buy_text}  {div_text}")
    lines.append("")
    lines.append(f"Symbols: {len(combine_holdings(accounts))}")
    lines.append(f"Monthly dividend goal: ${MONTHLY_DIVIDEND_GOAL:.2f}")
    lines.append(f"Covered call minimum: {MIN_SHARES_FOR_CALL:g} shares")
    return "\n".join(lines)


def _cli_holdings_path(argv):
    if argv is None:
        import argparse

        parser = argparse.ArgumentParser(description="Print the loaded holdings book")
        parser.add_argument("--holdings", default=None, help="Path to the local holdings JSON file")
        args = parser.parse_args()
        return args.holdings
    if argv and argv[0] == "--holdings" and len(argv) > 1:
        return argv[1]
    return None


def main(accounts: dict | None = None, argv=()) -> int:
    try:
        if accounts is None:
            path = _cli_holdings_path(argv)
            book = load_book(path)
            print(render_book(book["accounts"], book["cash"], book["as_of"], book["source"]))
        else:
            print(render_book(accounts))
    except HoldingsError as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
