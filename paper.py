"""Paper-only journal marks.

Reads a trade journal CSV and, for open paper longs, compares each stop and
target with a closing quote. This module does not place, route, or submit
orders. There is no broker client and no order API.

Market Watch owns IDEA/OPEN rows and LESSON. This module writes only
STATUS, EXIT_PRICE, EXIT_TIME_ET, RESULT_$, and RESULT_% when a completed
close crosses the stop or the target. EXIT_PRICE is that close. It is not a
fill at the stop or the target. A failed quote leaves the row unchanged.

The default run is a dry run. Pass ``--write`` to update the CSV.
"""

from __future__ import annotations

import argparse
import csv
import io
import math
import os
import sys
import tempfile
from datetime import datetime

from quotes import EASTERN, QuoteError, fetch_closing_quote, normalize_symbol

PAPER_CAPITAL = 10_000.0
MAX_RISK_PCT = 1.0
MAX_OPEN = 5
DEFAULT_JOURNAL_PATH = "/workspace/markets/journal/trade-journal.csv"
ENV_JOURNAL = "PAPER_JOURNAL"

OWNED_COLUMNS = ("STATUS", "EXIT_PRICE", "EXIT_TIME_ET", "RESULT_$", "RESULT_%")
LONG_SIDES = {"BUY", "SELL"}
PAPER_MODE = "PAPER"
LOGGED_MODE = "REAL-LOGGED"
ALLOWED_MODES = {PAPER_MODE, LOGGED_MODE}
OPEN_STATUS = "OPEN"
IDEA_STATUS = "IDEA"
MARK_FIELDS = ("ENTRY", "STOP", "TARGET", "SHARES")


class JournalError(ValueError):
    """The paper journal could not be read or saved."""


def resolve_journal_path(cli_path: str | None, environ: dict | None) -> str:
    """CLI path, then ``PAPER_JOURNAL``, then the default journal path."""
    if cli_path is not None and str(cli_path).strip() != "":
        return str(cli_path).strip()
    if environ is not None:
        raw = environ.get(ENV_JOURNAL)
        if raw is not None and str(raw).strip() != "":
            return str(raw).strip()
    return DEFAULT_JOURNAL_PATH


def parse_number(value):
    """Return ``(number, error)``. A blank cell is ``(None, None)``."""
    if value is None:
        return None, None
    text = str(value).strip()
    if text == "":
        return None, None
    cleaned = text.replace("$", "").replace(",", "").replace("%", "").strip()
    if cleaned == "":
        return None, f"{value!r} is not a number"
    try:
        number = float(cleaned)
    except ValueError:
        return None, f"{value!r} is not a number"
    if not math.isfinite(number):
        return None, f"{value!r} is not a number"
    return number, None


def cents(value: float) -> int:
    return int(round(float(value) * 100))


def format_signed_money(value: float) -> str:
    if value > 0:
        return f"+${value:.2f}"
    if value < 0:
        return f"-${abs(value):.2f}"
    return "$0.00"


def format_plain_money(value: float) -> str:
    return f"${value:.2f}"


def format_quote_time(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=EASTERN)
    else:
        moment = moment.astimezone(EASTERN)
    return moment.strftime("%Y-%m-%d %H:%M ET")


def _blank(row: dict, key: str) -> str:
    return str(row.get(key, "")).strip()


def _number(row: dict, key: str):
    if key not in row:
        return None, None
    number, error = parse_number(row.get(key))
    if error:
        return None, f"{key} {error}"
    return number, None


def coerce_quote(symbol: str, quote) -> dict:
    """Require a close, a source, and a time. A bare price is not a close."""
    if not isinstance(quote, dict):
        raise QuoteError(
            f"No closing quote for {symbol}: expected a close with a source and a time, "
            f"got {type(quote).__name__}. A last price is not a close."
        )
    close, error = parse_number(quote.get("close"))
    if error or close is None or close <= 0:
        raise QuoteError(f"No closing quote for {symbol}: close is missing or not a positive price")
    source = quote.get("source")
    if not isinstance(source, str) or not source.strip():
        raise QuoteError(f"No closing quote for {symbol}: closing quote has no source")
    stamp = quote.get("time")
    if isinstance(stamp, datetime):
        shown = format_quote_time(stamp)
    elif stamp is None or not str(stamp).strip():
        raise QuoteError(f"No closing quote for {symbol}: closing quote has no time")
    else:
        shown = str(stamp).strip()
    return {
        "symbol": symbol,
        "close": round(close, 2),
        "source": source.strip(),
        "time": shown,
    }


def load_journal(path: str) -> dict:
    """Load a journal CSV. A missing file is an empty report, not an exception."""
    if not os.path.exists(path):
        return {
            "state": "missing",
            "fieldnames": [],
            "rows": [],
            "message": f"Journal not found: {path}",
        }
    if os.path.isdir(path):
        raise JournalError(f"journal path is a directory: {path}")
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            content = handle.read()
    except OSError as exc:
        raise JournalError(f"could not read journal: {exc}") from exc
    if content.strip() == "":
        raise JournalError(f"journal is empty and has no header: {path}")
    reader = csv.reader(io.StringIO(content))
    try:
        fieldnames = next(reader)
    except StopIteration as exc:
        raise JournalError(f"journal is empty and has no header: {path}") from exc
    cleaned = [name.strip() for name in fieldnames]
    if not any(cleaned):
        raise JournalError("journal header is blank")
    if any(name == "" for name in cleaned):
        raise JournalError("journal header has a blank column")
    if len(set(cleaned)) != len(cleaned):
        raise JournalError("journal header has a duplicate column")
    rows = []
    for line_number, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        if len(cells) != len(cleaned):
            raise JournalError(
                f"row {line_number} has {len(cells)} columns, header has {len(cleaned)}"
            )
        rows.append(dict(zip(cleaned, cells)))
    state = "empty" if not rows else "ok"
    message = "The journal has no trades." if state == "empty" else ""
    return {"state": state, "fieldnames": cleaned, "rows": rows, "message": message}


def write_journal(path: str, fieldnames: list[str], rows: list[dict]) -> None:
    """Replace the CSV atomically. Only the caller decides which cells changed."""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    if not os.path.isdir(directory):
        raise JournalError(f"journal directory does not exist: {directory}")
    fd, tmp = tempfile.mkstemp(prefix=".paper-", suffix=".csv", dir=directory)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=fieldnames,
                lineterminator="\n",
                extrasaction="ignore",
            )
            writer.writeheader()
            for row in rows:
                writer.writerow({name: row.get(name, "") for name in fieldnames})
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def inspect_row(index: int, row: dict) -> dict:
    ticker_raw = _blank(row, "TICKER")
    ticker = None
    ticker_error = None
    if ticker_raw:
        try:
            ticker = normalize_symbol(ticker_raw)
        except QuoteError as exc:
            ticker_error = str(exc)
    entry, entry_error = _number(row, "ENTRY")
    stop, stop_error = _number(row, "STOP")
    target, target_error = _number(row, "TARGET")
    shares, shares_error = _number(row, "SHARES")
    size, size_error = _number(row, "SIZE_$")
    risk_pct, risk_error = _number(row, "RISK_%")
    result, result_error = _number(row, "RESULT_$")
    idea = _blank(row, "IDEA")
    field_errors = [
        message
        for message in (
            entry_error,
            stop_error,
            target_error,
            shares_error,
            size_error,
            risk_error,
            result_error,
        )
        if message
    ]
    return {
        "index": index,
        "id": _blank(row, "ID") or "?",
        "ticker": ticker or ticker_raw or "?",
        "cleaned_ticker": ticker,
        "ticker_ok": ticker is not None,
        "ticker_error": ticker_error,
        "mode": _blank(row, "MODE"),
        "mode_token": _blank(row, "MODE").upper(),
        "side": _blank(row, "SIDE"),
        "side_token": _blank(row, "SIDE").upper(),
        "status": _blank(row, "STATUS"),
        "status_token": _blank(row, "STATUS").upper(),
        "idea": idea,
        "theme": idea if idea else "(blank IDEA)",
        "entry": entry,
        "stop": stop,
        "target": target,
        "shares": shares,
        "size": size,
        "risk_pct": risk_pct,
        "result": None if result is None else round(result, 2),
        "field_errors": field_errors,
    }


def geometry_problems(item: dict) -> list[str]:
    """Long brackets only. A broken bracket is not marked."""
    problems = []
    if item["entry"] is not None and item["stop"] is not None and cents(item["stop"]) >= cents(item["entry"]):
        problems.append("long STOP must be below ENTRY")
    if item["entry"] is not None and item["target"] is not None and cents(item["target"]) <= cents(item["entry"]):
        problems.append("long TARGET must be above ENTRY")
    if item["stop"] is not None and item["target"] is not None and cents(item["stop"]) >= cents(item["target"]):
        problems.append("STOP must be below TARGET")
    return problems


def counts_as_open(item: dict) -> bool:
    return (
        item["mode_token"] == PAPER_MODE
        and item["status_token"] == OPEN_STATUS
        and item["side_token"] in LONG_SIDES
        and item["shares"] is not None
        and item["shares"] > 0
    )


def mark_blockers(item: dict) -> list[str]:
    """Field problems that make an exit price or a result unsafe to write."""
    blocked = []
    for message in item["field_errors"]:
        if message.startswith(MARK_FIELDS):
            blocked.append(message)
    return blocked


def rule_flags(item: dict) -> list[str]:
    flags = []
    if item["mode_token"] not in ALLOWED_MODES:
        shown = item["mode"] or "(blank)"
        flags.append(f"MODE {shown} is not PAPER or REAL-LOGGED. No order was placed.")
    if item["side_token"] not in LONG_SIDES:
        shown = item["side"] or "(blank)"
        flags.append(f"SIDE {shown} is not a long BUY or SELL. No shorting, no options, no leverage.")
    if item["shares"] is not None and item["shares"] < 0:
        flags.append(f"SHARES {item['shares']} is negative. That is a short. No short was marked.")
    if item["size"] is not None and item["size"] < 0:
        flags.append(f"SIZE_$ {item['size']} is negative. Nothing was placed.")
    if item["risk_pct"] is not None and item["risk_pct"] > MAX_RISK_PCT:
        flags.append(
            f"RISK_% {item['risk_pct']:.2f} exceeds the {MAX_RISK_PCT:g}% maximum "
            f"of the ${PAPER_CAPITAL:.0f} paper account."
        )
    if (
        item["entry"] is not None
        and item["stop"] is not None
        and item["shares"] is not None
        and item["shares"] > 0
    ):
        dollars = abs(item["entry"] - item["stop"]) * item["shares"]
        pct = dollars / PAPER_CAPITAL * 100
        if pct > MAX_RISK_PCT + 1e-9:
            flags.append(
                f"computed risk ${dollars:.2f} is {pct:.2f}% of ${PAPER_CAPITAL:.0f} pretend capital, "
                f"over the {MAX_RISK_PCT:g}% maximum."
            )
    if counts_as_open(item):
        for problem in geometry_problems(item):
            flags.append(f"{problem}. Row was not marked.")
        risk_known = item["risk_pct"] is not None or (
            item["entry"] is not None and item["stop"] is not None and item["shares"] is not None
        )
        if not risk_known:
            flags.append("risk is not recorded, so the 1% rule could not be checked.")
    for message in item["field_errors"]:
        if message.startswith(MARK_FIELDS):
            flags.append(f"{message}. No price and no result were invented.")
        else:
            flags.append(message)
    return flags


def _notional(item: dict):
    if item["size"] is not None and item["size"] >= 0:
        return item["size"], "SIZE_$"
    if item["shares"] is not None and item["entry"] is not None and item["shares"] > 0 and item["entry"] > 0:
        return round(item["shares"] * item["entry"], 2), "SHARES x ENTRY"
    return None, None


def _label(item: dict) -> str:
    return f"ID {item['id']} {item['ticker']}"


def _fetch_quotes(symbols: list[str], fetcher) -> tuple[dict, dict]:
    quotes = {}
    failures = {}
    for symbol in symbols:
        if symbol in quotes or symbol in failures:
            continue
        try:
            quotes[symbol] = coerce_quote(symbol, fetcher(symbol))
        except QuoteError as exc:
            failures[symbol] = str(exc)
    return quotes, failures


def _long_result(item: dict, close: float):
    if item["entry"] is None or item["entry"] <= 0 or item["shares"] is None or item["shares"] <= 0:
        return None, None
    dollars = round((close - item["entry"]) * item["shares"], 2)
    pct = round((close - item["entry"]) / item["entry"] * 100, 2)
    return dollars, pct


def _decide(item: dict, quote: dict) -> dict:
    close = quote["close"]
    problems = geometry_problems(item)
    hit_stop = item["stop"] is not None and cents(close) <= cents(item["stop"])
    hit_target = item["target"] is not None and cents(close) >= cents(item["target"])
    if problems:
        reason = "geometry"
    elif item["stop"] is None and item["target"] is None:
        reason = "no-levels"
    elif hit_stop and hit_target:
        reason = "both"
    elif hit_stop:
        reason = "stop"
    elif hit_target:
        reason = "target"
    else:
        reason = "open"
    update = None
    closed = None
    if reason in {"stop", "target"}:
        update = {
            "STATUS": "STOP" if reason == "stop" else "TARGET",
            "EXIT_PRICE": f"{close:.2f}",
            "EXIT_TIME_ET": quote["time"],
        }
        dollars, pct = _long_result(item, close)
        if dollars is not None and pct is not None:
            update["RESULT_$"] = f"{dollars:.2f}"
            update["RESULT_%"] = f"{pct:.2f}"
            closed = {
                "id": item["id"],
                "ticker": item["ticker"],
                "idea": item["theme"],
                "result": dollars,
            }
    unrealized = None
    if update is None:
        dollars, _pct = _long_result(item, close)
        unrealized = dollars
    return {"reason": reason, "update": update, "closed": closed, "unrealized": unrealized}


def _quote_phrase(quote: dict) -> str:
    return f"close {quote['close']:.2f} at {quote['time']} source: {quote['source']}"


def _describe(item: dict, quote: dict, decision: dict) -> str:
    label = _label(item)
    heard = _quote_phrase(quote)
    reason = decision["reason"]
    if reason == "stop":
        written = decision["update"]
        result = ""
        if "RESULT_$" in written:
            result = f" RESULT_$={written['RESULT_$']} RESULT_%={written['RESULT_%']}."
        else:
            result = " RESULT_$ and RESULT_% left blank because ENTRY or SHARES could not price a long result."
        return (
            f"{label}: {heard}. Close is at or below STOP {item['stop']:.2f}, so STATUS=STOP. "
            f"EXIT_PRICE={written['EXIT_PRICE']} (the closing quote, not a fill at the stop).{result}"
        )
    if reason == "target":
        written = decision["update"]
        result = ""
        if "RESULT_$" in written:
            result = f" RESULT_$={written['RESULT_$']} RESULT_%={written['RESULT_%']}."
        else:
            result = " RESULT_$ and RESULT_% left blank because ENTRY or SHARES could not price a long result."
        return (
            f"{label}: {heard}. Close is at or above TARGET {item['target']:.2f}, so STATUS=TARGET. "
            f"EXIT_PRICE={written['EXIT_PRICE']} (the closing quote, not a fill at the target).{result}"
        )
    if reason == "geometry":
        problems = "; ".join(geometry_problems(item))
        mark = _unrealized_phrase(decision["unrealized"])
        return f"{label}: {heard}. Not marked: {problems}. STATUS stays OPEN.{mark}"
    if reason == "both":
        mark = _unrealized_phrase(decision["unrealized"])
        return (
            f"{label}: {heard}. Close crossed both STOP and TARGET. "
            f"Row was not marked, so no exit was chosen.{mark}"
        )
    if reason == "no-levels":
        mark = _unrealized_phrase(decision["unrealized"])
        return f"{label}: {heard}. No STOP or TARGET on the row. STATUS stays OPEN. No exit written.{mark}"
    mark = _unrealized_phrase(decision["unrealized"])
    window = _window_phrase(item)
    return f"{label}: {heard}. {window} STATUS stays OPEN. No exit written.{mark}"


def _window_phrase(item: dict) -> str:
    if item["stop"] is not None and item["target"] is not None:
        return f"Close is between STOP {item['stop']:.2f} and TARGET {item['target']:.2f}."
    if item["stop"] is not None:
        return f"Close is above STOP {item['stop']:.2f}. TARGET is blank, so only the stop was checked."
    if item["target"] is not None:
        return f"Close is below TARGET {item['target']:.2f}. STOP is blank, so only the target was checked."
    return "No stop or target."


def _unrealized_phrase(unrealized) -> str:
    if unrealized is None:
        return " Open P/L was not computed."
    return (
        f" Unrealized mark {format_signed_money(unrealized)} is not an exit and is not written."
    )


def _extreme(closed: list[dict], want_high: bool):
    if not closed:
        return None
    chosen = closed[0]
    for row in closed[1:]:
        better = row["result"] > chosen["result"] if want_high else row["result"] < chosen["result"]
        if better:
            chosen = row
    return chosen


def _themes(closed: list[dict], open_marks: list[dict]) -> list[dict]:
    order = []
    buckets: dict[str, dict] = {}

    def slot(idea: str) -> dict:
        if idea not in buckets:
            buckets[idea] = {"closed": [], "open": []}
            order.append(idea)
        return buckets[idea]

    for row in closed:
        slot(row["idea"])["closed"].append(row["result"])
    for row in open_marks:
        slot(row["idea"])["open"].append(row["result"])
    themes = []
    for idea in order:
        bucket = buckets[idea]
        themes.append(
            {
                "idea": idea,
                "closed_pl": round(sum(bucket["closed"]), 2) if bucket["closed"] else None,
                "open_pl": round(sum(bucket["open"]), 2) if bucket["open"] else None,
                "closed_count": len(bucket["closed"]),
                "open_count": len(bucket["open"]),
            }
        )
    return themes


def _scorecard(closed, open_marks, incoming_open, open_remaining, open_skipped, logged) -> dict:
    wins = [row for row in closed if row["result"] > 0]
    losses = [row for row in closed if row["result"] < 0]
    scratches = [row for row in closed if row["result"] == 0]
    logged_results = [row["result"] for row in logged if row.get("result") is not None]
    return {
        "capital": PAPER_CAPITAL,
        "incoming_open": incoming_open,
        "open_positions": open_remaining,
        "closed_count": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "scratches": len(scratches),
        "win_rate": (len(wins) / len(closed)) if closed else None,
        "avg_win": round(sum(row["result"] for row in wins) / len(wins), 2) if wins else None,
        "avg_loss": round(sum(row["result"] for row in losses) / len(losses), 2) if losses else None,
        "best": _extreme(closed, True),
        "worst": _extreme(closed, False),
        "closed_pl": round(sum(row["result"] for row in closed), 2) if closed else None,
        "open_pl": round(sum(row["result"] for row in open_marks), 2) if open_marks else None,
        "open_marked": len(open_marks),
        "open_skipped": open_skipped,
        "themes": _themes(closed, open_marks),
        "logged_count": len(logged),
        "logged_pl": round(sum(logged_results), 2) if logged_results else None,
        "max_open": MAX_OPEN,
        "max_risk_pct": MAX_RISK_PCT,
    }


def _empty_scorecard() -> dict:
    return _scorecard([], [], 0, 0, 0, [])


def _owned_write_block(fieldnames: list[str]):
    missing = [name for name in OWNED_COLUMNS if name not in fieldnames]
    if not missing:
        return True, None
    return False, "journal is missing column(s): " + ", ".join(missing) + ". Journal not written."


def evaluate_journal(fieldnames: list[str], rows: list[dict], fetcher) -> dict:
    """Mark open paper longs from closing quotes and score the book.

    ``fetcher`` receives a symbol and returns a mapping with ``close``,
    ``source``, and ``time``, or raises ``QuoteError``. Nothing is written
    here. ``rows`` is not mutated.
    """
    items = [inspect_row(index, row) for index, row in enumerate(rows)]
    violations = [f"{_label(item)}: {flag}" for item in items for flag in rule_flags(item)]
    notes = []
    idea_rows = 0
    logged = []
    closed = []
    open_items = []

    for item in items:
        if item["mode_token"] == LOGGED_MODE:
            notes.append(
                f"{_label(item)}: REAL-LOGGED is a record of a trade already placed by hand. "
                "paper.py did not mark it and did not place anything."
            )
            if item["result"] is not None:
                logged.append(
                    {
                        "id": item["id"],
                        "ticker": item["ticker"],
                        "idea": item["theme"],
                        "result": item["result"],
                    }
                )
            continue
        if item["status_token"] in {"", IDEA_STATUS} and item["mode_token"] == PAPER_MODE:
            idea_rows += 1
        if item["mode_token"] == PAPER_MODE and item["status_token"] not in {"", IDEA_STATUS, OPEN_STATUS}:
            if item["result"] is None:
                notes.append(f"{_label(item)}: closed paper row has no RESULT_$. Omitted from P/L.")
            else:
                closed.append(
                    {
                        "id": item["id"],
                        "ticker": item["ticker"],
                        "idea": item["theme"],
                        "result": item["result"],
                    }
                )
        if (
            item["mode_token"] == PAPER_MODE
            and item["status_token"] == OPEN_STATUS
            and item["side_token"] in LONG_SIDES
            and item["shares"] is not None
            and item["shares"] == 0
        ):
            notes.append(f"{_label(item)}: SHARES is 0. Not an open position. Row unchanged.")
        if (
            item["mode_token"] == PAPER_MODE
            and item["status_token"] == OPEN_STATUS
            and item["side_token"] in LONG_SIDES
            and item["shares"] is None
            and not any(message.startswith("SHARES") for message in item["field_errors"])
        ):
            notes.append(f"{_label(item)}: SHARES is blank. Not marked. No result invented.")
        if counts_as_open(item):
            open_items.append(item)

    incoming_open = len(open_items)
    if incoming_open > MAX_OPEN:
        violations.append(
            f"OPEN paper positions: {incoming_open} (max {MAX_OPEN}). "
            "paper.py did not open or drop a row to force the count down."
        )

    notionals = []
    missing_notional = 0
    for item in open_items:
        amount, basis = _notional(item)
        if amount is None:
            missing_notional += 1
            notes.append(f"{_label(item)}: no SIZE_$ or SHARES x ENTRY, so it is left out of the leverage sum.")
        else:
            notionals.append((item, amount, basis))
    if notionals:
        total_notional = round(sum(amount for _item, amount, _basis in notionals), 2)
        bases = ", ".join(sorted({basis for _item, _amount, basis in notionals}))
        if total_notional > PAPER_CAPITAL:
            violations.append(
                f"Open paper notional {format_plain_money(total_notional)} ({bases}) exceeds "
                f"${PAPER_CAPITAL:.0f} pretend capital. No leverage, and nothing was placed."
            )
        notes.append(
            f"Open paper notional {format_plain_money(total_notional)} from {bases} "
            f"against ${PAPER_CAPITAL:.0f} pretend capital."
        )
    if missing_notional:
        notes.append(
            f"Leverage check incomplete: {missing_notional} open paper row(s) have no notional."
        )

    to_price = []
    actions = []
    quote_failures = []
    unpriced = 0
    for item in open_items:
        blockers = mark_blockers(item)
        if not item["ticker_ok"]:
            message = item["ticker_error"] or "invalid ticker"
            line = (
                f"{_label(item)}: QUOTE FAILED: {message} "
                "Row unchanged. No price and no result were invented."
            )
            actions.append(line)
            quote_failures.append(line)
            continue
        if blockers:
            unpriced += 1
            actions.append(
                f"{_label(item)}: not marked because {'; '.join(blockers)}. "
                "Row unchanged. No price and no result were invented."
            )
            continue
        to_price.append(item)

    quotes, failures = _fetch_quotes(
        [item["cleaned_ticker"] for item in to_price],
        fetcher,
    )
    updates = {}
    open_marks = []
    exited = 0
    open_skipped = len(quote_failures) + unpriced
    for item in to_price:
        symbol = item["cleaned_ticker"]
        if symbol in failures:
            line = (
                f"{_label(item)}: QUOTE FAILED: {failures[symbol]} "
                "Row unchanged. No price and no result were invented."
            )
            actions.append(line)
            quote_failures.append(line)
            open_skipped += 1
            continue
        decision = _decide(item, quotes[symbol])
        actions.append(_describe(item, quotes[symbol], decision))
        if decision["update"]:
            updates[item["index"]] = decision["update"]
            exited += 1
            if decision["closed"] is not None:
                closed.append(decision["closed"])
            else:
                notes.append(
                    f"{_label(item)}: exit recorded from the close, but RESULT was left blank. "
                    "No P/L was invented."
                )
        elif decision["unrealized"] is not None:
            open_marks.append(
                {
                    "id": item["id"],
                    "ticker": item["ticker"],
                    "idea": item["theme"],
                    "result": decision["unrealized"],
                }
            )
        else:
            open_skipped += 1
            notes.append(f"{_label(item)}: still open, and open P/L was not computed. No result invented.")

    rows_out = [dict(row) for row in rows]
    for index, changes in updates.items():
        unknown = set(changes) - set(OWNED_COLUMNS)
        if unknown:
            raise JournalError(
                "refusing to write columns owned by other tools: " + ", ".join(sorted(unknown))
            )
        rows_out[index].update(changes)
    can_write, write_block_reason = _owned_write_block(fieldnames)
    if idea_rows:
        notes.append(
            f"IDEA or blank STATUS rows: {idea_rows}. Those are not open positions and were not marked."
        )
    return {
        "fieldnames": list(fieldnames),
        "rows_out": rows_out,
        "updates": updates,
        "actions": actions,
        "violations": violations,
        "quote_failures": quote_failures,
        "notes": notes,
        "can_write": can_write,
        "write_block_reason": write_block_reason,
        "scorecard": _scorecard(
            closed,
            open_marks,
            incoming_open,
            incoming_open - exited,
            open_skipped,
            logged,
        ),
        "logged": logged,
    }


def _empty_report(path: str, message: str, dry_run: bool, state: str) -> dict:
    return {
        "path": path,
        "dry_run": dry_run,
        "state": state,
        "message": message,
        "fieldnames": [],
        "rows_out": [],
        "updates": {},
        "actions": [],
        "violations": [],
        "quote_failures": [],
        "notes": [],
        "can_write": False,
        "write_block_reason": None,
        "scorecard": _empty_scorecard(),
        "logged": [],
    }


def _fmt_optional_money(value) -> str:
    if value is None:
        return "n/a"
    return format_signed_money(value)


def _fmt_rate(score: dict) -> str:
    if score["win_rate"] is None:
        return "n/a"
    percent = score["win_rate"] * 100
    return (
        f"{percent:.2f}% ({score['wins']} win, {score['losses']} loss, "
        f"{score['scratches']} scratch of {score['closed_count']} closed)"
    )


def _fmt_idea(row) -> str:
    if row is None:
        return "none"
    return f"{row['idea']} ({row['ticker']}, ID {row['id']}) {format_signed_money(row['result'])}"


def _fmt_avg(value) -> str:
    if value is None:
        return "n/a"
    return format_signed_money(value)


def _against_capital(score: dict) -> str:
    parts = [f"pretend capital {format_plain_money(score['capital'])}"]
    parts.append(f"closed paper P/L {_fmt_optional_money(score['closed_pl'])}")
    if score["open_pl"] is None and score["open_skipped"]:
        parts.append(f"open paper P/L n/a ({score['open_skipped']} open row(s) omitted)")
    elif score["open_pl"] is None:
        parts.append("open paper P/L n/a")
    else:
        extra = ""
        if score["open_skipped"]:
            extra = f" ({score['open_marked']} marked, {score['open_skipped']} omitted)"
        parts.append(f"open paper P/L {format_signed_money(score['open_pl'])}{extra}")
    line = "Against capital: " + "; ".join(parts) + "."
    complete_open = score["open_skipped"] == 0 and (score["open_pl"] is not None or score["open_positions"] == 0)
    if score["closed_pl"] is not None and complete_open:
        open_pl = 0.0 if score["open_pl"] is None else score["open_pl"]
        equity = round(score["capital"] + score["closed_pl"] + open_pl, 2)
        if score["open_pl"] is None:
            detail = "capital plus closed paper P/L; no open marks; not a broker balance"
        else:
            detail = "capital plus closed P/L and open marks; not a broker balance"
        line += f" Marked paper equity {format_plain_money(equity)} ({detail})."
    return line


def render_report(report: dict) -> str:
    score = report["scorecard"]
    mode = "dry-run" if report.get("dry_run", True) else "write"
    lines = [
        "=" * 60,
        "            PAPER SCORECARD",
        "=" * 60,
        "Paper only. No broker. No orders.",
        f"Mode: {mode}",
        f"Journal: {report.get('path', '')}",
        "Exit rule: a PAPER long with STATUS OPEN is marked only from a closing quote.",
        "Close at or below STOP writes STATUS=STOP. Close at or above TARGET writes STATUS=TARGET.",
        "EXIT_PRICE is that close, not a fill at the stop or target. Last price is never used.",
        f"Rules: ${PAPER_CAPITAL:.0f} pretend capital, max {MAX_RISK_PCT:g}% risk, max {MAX_OPEN} open,",
        "long only, no leverage, no shorting, no options. MODE is PAPER or REAL-LOGGED.",
    ]
    if report.get("message"):
        lines.append(report["message"])
    if report.get("state") in {"missing", "empty"}:
        lines.append("No trades were invented.")
    if report.get("actions"):
        lines.append("")
        if report.get("dry_run", True):
            lines.append("Marks (dry-run, not written)")
        else:
            lines.append("Marks")
        lines.extend(report["actions"])
    elif report.get("state") == "ok":
        lines.append("No open paper positions to mark.")
    lines.extend(
        [
            "",
            f"Pretend capital: {format_plain_money(score['capital'])}",
            f"Open paper positions: {score['open_positions']} (max {score['max_open']})",
            f"Closed paper trades: {score['closed_count']}",
            f"Closed paper P/L: {_fmt_optional_money(score['closed_pl'])}",
            f"Open paper P/L: {_fmt_optional_money(score['open_pl'])}",
            _against_capital(score),
            f"Win rate: {_fmt_rate(score)}",
            f"Average win: {_fmt_avg(score['avg_win'])}",
            f"Average loss: {_fmt_avg(score['avg_loss'])}",
            f"Best idea: {_fmt_idea(score['best'])}",
            f"Worst idea: {_fmt_idea(score['worst'])}",
            "Themes are the IDEA column. The journal has no separate theme field.",
        ]
    )
    if score["themes"]:
        lines.append("P/L by theme (IDEA column):")
        for theme in score["themes"]:
            lines.append(
                f"  {theme['idea']}: closed {_fmt_optional_money(theme['closed_pl'])}, "
                f"open {_fmt_optional_money(theme['open_pl'])}"
            )
    else:
        lines.append("P/L by theme (IDEA column): none")
    if score["logged_count"]:
        logged_pl = _fmt_optional_money(score["logged_pl"])
        lines.append(
            f"REAL-LOGGED records: {score['logged_count']} (record only, not in paper P/L; recorded P/L {logged_pl})."
        )
    else:
        lines.append("REAL-LOGGED records: 0")
    if report.get("notes"):
        lines.append("")
        lines.append("Notes")
        lines.extend(report["notes"])
    lines.append("")
    if report.get("violations"):
        lines.append("Rule violations (nothing was placed):")
        lines.extend(report["violations"])
    else:
        lines.append("Rule violations: none")
    lines.append("")
    if report.get("quote_failures"):
        lines.append("Quote failures:")
        lines.extend(report["quote_failures"])
    else:
        lines.append("Quote failures: none")
    lines.append("=" * 60)
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Mark a paper journal from closing quotes. Does not place orders.",
        exit_on_error=False,
    )
    parser.add_argument("journal", nargs="?", default=None, help="CSV path. Overrides PAPER_JOURNAL.")
    parser.add_argument("--journal", dest="journal_opt", default=None, help="CSV path. Overrides PAPER_JOURNAL.")
    parser.add_argument("--write", action="store_true", help="Write STATUS, EXIT, and RESULT columns.")
    parser.add_argument("--dry-run", action="store_true", help="Show marks and do not write. This is the default.")
    return parser


def _run_report(path: str, dry_run: bool, fetcher) -> dict:
    loaded = load_journal(path)
    if loaded["state"] == "missing":
        return _empty_report(path, loaded["message"], dry_run, "missing")
    report = evaluate_journal(loaded["fieldnames"], loaded["rows"], fetcher)
    report["path"] = path
    report["dry_run"] = dry_run
    report["state"] = loaded["state"]
    report["message"] = loaded["message"]
    return report


def main(argv=(), environ: dict | None = None, fetcher=fetch_closing_quote) -> int:
    use_env = environ if environ is not None else (os.environ if argv is None else None)
    try:
        args = _parser().parse_args(None if argv is None else list(argv))
    except (argparse.ArgumentError, SystemExit) as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.write and args.dry_run:
        print("pass either --write or --dry-run", file=sys.stderr)
        return 2
    if args.journal and args.journal_opt and os.path.abspath(args.journal) != os.path.abspath(args.journal_opt):
        print("pass the journal path once", file=sys.stderr)
        return 2
    dry_run = not args.write
    path = resolve_journal_path(args.journal_opt or args.journal, use_env)
    try:
        report = _run_report(path, dry_run, fetcher)
    except JournalError as exc:
        print(exc, file=sys.stderr)
        return 1
    text = render_report(report)
    if dry_run:
        text += "\nDry run. Journal not written."
        print(text)
        return 0
    if not report["updates"]:
        text += "\nNo result changes. Journal not written."
        print(text)
        return 0
    if not report["can_write"]:
        text += "\n" + (report["write_block_reason"] or "Journal not written.")
        print(text)
        return 1
    try:
        write_journal(path, report["fieldnames"], report["rows_out"])
    except (JournalError, OSError) as exc:
        print(text)
        print(exc, file=sys.stderr)
        return 1
    text += (
        "\nWrote "
        + path
        + ". Only STATUS, EXIT_PRICE, EXIT_TIME_ET, RESULT_$, and RESULT_% were updated."
    )
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
