import json
from pathlib import Path

import pytest

from dashboard import main as dashboard_main
from portfolio import (
    DEFAULT_HOLDINGS_PATH,
    ENV_HOLDINGS,
    HoldingsError,
    load_book,
    reset_holdings_cache,
    resolve_holdings_path,
)
from dividends import main as dividends_main
from tracker import main as tracker_main
from trades import main as trades_main


ROOT = Path(__file__).resolve().parents[1]
REAL_MARKERS = (
    "186.14",
    "217.64",
    "22.94",
    "123.44",
    "420.10",
    "241.00",
    "roth_ira =",
    "Panic sold 8 shares",
)


def _write_book(path: Path, **overrides):
    payload = {
        "accounts": {
            "Roth IRA": {"EXAMP": {"shares": 10.0, "buy_price": 12.34, "annual_div": 0.5}},
            "Individual TOD Brokerage": {},
        },
        "cash": {"Roth IRA": 25.0, "Individual TOD Brokerage": 5.0},
        "trades": [],
        "as_of": "EXAMPLE test stamp",
        "source": "EXAMPLE temp holdings",
    }
    payload.update(overrides)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_path_order_is_cli_then_env_then_default(tmp_path):
    cli = str(tmp_path / "cli.json")
    env_path = str(tmp_path / "env.json")
    chosen, looked = resolve_holdings_path(cli, {ENV_HOLDINGS: env_path})
    assert chosen == cli
    chosen, looked = resolve_holdings_path(None, {ENV_HOLDINGS: env_path})
    assert chosen == env_path
    chosen, looked = resolve_holdings_path(None, {})
    assert chosen == DEFAULT_HOLDINGS_PATH
    assert DEFAULT_HOLDINGS_PATH == "/workspace/markets/holdings/holdings.json"
    assert ENV_HOLDINGS == "STOCK_TRADER_HOLDINGS"


def test_temp_file_holdings_load(tmp_path):
    reset_holdings_cache()
    path = _write_book(tmp_path / "book.json")
    book = load_book(str(path), {}, reload=True)
    assert book["portfolio"]["EXAMP"]["shares"] == 10.0
    assert book["cash"]["Roth IRA"] == 25.0
    assert book["as_of"] == "EXAMPLE test stamp"


def test_missing_file_names_every_place_it_looked(tmp_path, capsys, monkeypatch):
    reset_holdings_cache()
    missing = str(tmp_path / "missing.json")
    monkeypatch.setenv(ENV_HOLDINGS, missing)
    with pytest.raises(HoldingsError, match="Holdings file not found"):
        load_book(None, {ENV_HOLDINGS: missing}, reload=True)
    assert dashboard_main(argv=["--holdings", missing], prices={}, now="now") == 1
    output = capsys.readouterr().out
    assert missing in output
    assert "STOCK_TRADER_HOLDINGS" in output
    assert "Holdings were not invented." in output
    assert tracker_main(argv=["--holdings", missing]) == 1
    assert dividends_main(argv=["--holdings", missing]) == 1
    assert trades_main(argv=["--holdings", missing]) == 1


def test_malformed_file_fails_with_the_field_name(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(HoldingsError, match="JSON"):
        load_book(str(path), {}, reload=True)
    path.write_text(
        json.dumps({"accounts": {"Roth IRA": {"EXAMP": {"shares": 1, "buy_price": -2}}}, "as_of": "x", "source": "y"}),
        encoding="utf-8",
    )
    with pytest.raises(HoldingsError, match="buy_price"):
        load_book(str(path), {}, reload=True)


def test_null_cost_and_null_dividend_are_accepted(tmp_path):
    path = _write_book(
        tmp_path / "nulls.json",
        accounts={
            "Roth IRA": {"EXAMP": {"shares": 3.0, "buy_price": None, "annual_div": None}},
            "Individual TOD Brokerage": {},
        },
    )
    book = load_book(str(path), {}, reload=True)
    row = book["accounts"]["Roth IRA"]["EXAMP"]
    assert row["buy_price"] is None
    assert row["annual_div"] is None


def test_dashboard_shows_cash_and_as_of_from_the_file(tmp_path, capsys):
    reset_holdings_cache()
    path = _write_book(tmp_path / "book.json")
    code = dashboard_main(
        argv=["--holdings", str(path)],
        prices={"EXAMP": 15},
        now="Wednesday December 30, 2026 - 06:27 PM ET",
        dividend_fetcher=lambda symbol: (_ for _ in ()).throw(AssertionError("stored dividend")),
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "As of: EXAMPLE test stamp" in output
    assert "Source: EXAMPLE temp holdings" in output
    assert "Cash:" in output
    assert "$25.00" in output
    assert "EXAMP" in output


def test_importing_portfolio_does_not_require_the_file(monkeypatch):
    reset_holdings_cache()
    monkeypatch.delenv(ENV_HOLDINGS, raising=False)
    import portfolio

    assert portfolio.MONTHLY_DIVIDEND_GOAL == 25.00
    assert "HOLDINGS" in portfolio.render_book(
        {"Roth IRA": {}, "Individual TOD Brokerage": {}}
    )


def test_committed_repo_has_no_hard_coded_real_positions():
    skip_dirs = {".git", ".venv", "venv", "__pycache__", ".pytest_cache"}
    texts = []
    for path in ROOT.rglob("*"):
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.suffix.lower() not in {".py", ".md", ".json", ".txt"}:
            continue
        if path.name == "test_holdings.py":
            continue
        texts.append((path, path.read_text(encoding="utf-8")))
    offenders = []
    for path, text in texts:
        for marker in REAL_MARKERS:
            if marker in text:
                offenders.append(f"{path.relative_to(ROOT)}: {marker}")
        if path.name in {"portfolio.py", "README.md", "holdings.example.json"}:
            for ticker in ("SCHD", "NVDA", "CIFR", "CBAS"):
                if ticker in text:
                    offenders.append(f"{path.relative_to(ROOT)}: {ticker}")
    assert offenders == []
    example = (ROOT / "holdings.example.json").read_text(encoding="utf-8")
    assert "EXAMPLE" in example
    assert "EXAMP" in example
