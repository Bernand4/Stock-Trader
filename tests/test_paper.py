import csv
from pathlib import Path

from paper import (
    DEFAULT_JOURNAL_PATH,
    OWNED_COLUMNS,
    evaluate_journal,
    main,
    render_report,
    resolve_journal_path,
)
from quotes import QuoteError

COLUMNS = [
    "ID",
    "TIME_ET",
    "BOT",
    "MODE",
    "TICKER",
    "SIDE",
    "IDEA",
    "SOURCE",
    "SCORE",
    "ENTRY",
    "STOP",
    "TARGET",
    "SIZE_$",
    "SHARES",
    "RISK_%",
    "RISK CHECK",
    "STATUS",
    "EXIT_PRICE",
    "EXIT_TIME_ET",
    "RESULT_$",
    "RESULT_%",
    "LESSON",
]

PROTECTED = [name for name in COLUMNS if name not in OWNED_COLUMNS]


def _with(row, **overrides):
    row.update(overrides)
    return row


def make_row(**overrides):
    row = {name: "" for name in COLUMNS}
    row.update(
        {
            "ID": "1",
            "TIME_ET": "2026-11-28 16:44 ET",
            "BOT": "market-watch",
            "MODE": "PAPER",
            "TICKER": "AAA",
            "SIDE": "BUY",
            "IDEA": "power demand",
            "SOURCE": "morning note",
            "SCORE": "7",
            "ENTRY": "10.00",
            "STOP": "9.00",
            "TARGET": "12.00",
            "SIZE_$": "100.00",
            "SHARES": "10",
            "RISK_%": "0.10",
            "RISK CHECK": "PASS",
            "STATUS": "OPEN",
            "LESSON": 'Said "wait", then review',
        }
    )
    row.update(overrides)
    return row


def dump_csv(path, rows, fieldnames=None):
    names = list(fieldnames or COLUMNS)
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=names, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name, "") for name in names})


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def closing(price, source="yfinance history Close", when="2026-11-26 00:00 ET"):
    return {"close": price, "source": source, "time": when}


def prices_for(prices):
    def fetcher(symbol):
        if symbol not in prices:
            raise QuoteError(f"No closing quote for {symbol}")
        return closing(prices[symbol])

    return fetcher


def test_header_only_scorecard_is_empty(tmp_path, capsys):
    path = tmp_path / "journal.csv"
    dump_csv(path, [])

    def fetcher(symbol):
        raise AssertionError(symbol)

    assert main(["--journal", str(path)], environ={}, fetcher=fetcher) == 0
    output = capsys.readouterr().out
    assert "The journal has no trades." in output
    assert "No trades were invented." in output
    assert "Pretend capital: $10000.00" in output
    assert "Closed paper P/L: n/a" in output
    assert "Open paper P/L: n/a" in output
    assert "Win rate: n/a" in output
    assert "Average win: n/a" in output
    assert "Average loss: n/a" in output
    assert "Best idea: none" in output
    assert "Worst idea: none" in output
    assert "P/L by theme (IDEA column): none" in output
    assert "Themes are the IDEA column." in output
    assert "Rule violations: none" in output
    assert "Quote failures: none" in output
    assert "Dry run. Journal not written." in output


def test_missing_journal_does_not_invent_or_fetch(tmp_path, capsys):
    missing = tmp_path / "absent.csv"

    def fetcher(symbol):
        raise AssertionError(symbol)

    assert main(["--journal", str(missing), "--write"], environ={}, fetcher=fetcher) == 0
    output = capsys.readouterr().out
    assert f"Journal not found: {missing}" in output
    assert "No trades were invented." in output
    assert "Closed paper P/L: n/a" in output
    assert "Best idea: none" in output
    assert not missing.exists()


def test_stop_and_target_use_the_close_and_leave_other_columns(tmp_path, capsys):
    stop_path = tmp_path / "stop.csv"
    target_path = tmp_path / "target.csv"
    names = COLUMNS + ["NOTES"]
    lesson = 'Said "wait", then review'
    stopped = make_row(NOTES="keep me", LESSON=lesson)
    targeted = make_row(ID="2", TICKER="BBB", IDEA="rates", NOTES="keep me", LESSON=lesson)
    dump_csv(stop_path, [stopped], names)
    dump_csv(target_path, [targeted], names)
    original = stop_path.read_bytes()

    assert main(["--journal", str(stop_path)], environ={}, fetcher=prices_for({"AAA": 8.50})) == 0
    dry = capsys.readouterr().out
    assert stop_path.read_bytes() == original
    assert "Dry run. Journal not written." in dry
    assert "EXIT_PRICE=8.50" in dry
    assert "not a fill at the stop" in dry
    assert "source: yfinance history Close" in dry
    assert "RESULT_$=-15.00" in dry

    assert main(["--journal", str(stop_path), "--write"], environ={}, fetcher=prices_for({"AAA": 8.50})) == 0
    written = capsys.readouterr().out
    assert "Wrote" in written
    saved = read_csv(stop_path)[0]
    assert saved["STATUS"] == "STOP"
    assert saved["EXIT_PRICE"] == "8.50"
    assert saved["EXIT_TIME_ET"] == "2026-11-26 00:00 ET"
    assert saved["RESULT_$"] == "-15.00"
    assert saved["RESULT_%"] == "-15.00"
    assert saved["LESSON"] == lesson
    assert saved["NOTES"] == "keep me"
    assert saved["ENTRY"] == "10.00"
    assert saved["STOP"] == "9.00"
    assert saved["TARGET"] == "12.00"
    assert saved["SOURCE"] == "morning note"
    assert saved["RISK CHECK"] == "PASS"
    for name in PROTECTED:
        assert saved[name] == stopped[name]

    assert main(["--journal", str(target_path), "--write"], environ={}, fetcher=prices_for({"BBB": 13})) == 0
    target = read_csv(target_path)[0]
    assert target["STATUS"] == "TARGET"
    assert target["EXIT_PRICE"] == "13.00"
    assert target["RESULT_$"] == "30.00"
    assert target["RESULT_%"] == "30.00"
    assert target["TARGET"] == "12.00"
    assert target["LESSON"] == lesson
    assert "not a fill at the target" in capsys.readouterr().out


def test_open_position_between_stop_and_target_is_not_an_exit():
    row = make_row(IDEA="")
    calls = []

    def fetcher(symbol):
        calls.append(symbol)
        return closing(10.50)

    report = evaluate_journal(COLUMNS, [row, make_row(ID="2")], fetcher)
    assert calls == ["AAA"]
    assert report["updates"] == {}
    assert report["rows_out"][0]["STATUS"] == "OPEN"
    assert report["rows_out"][0]["RESULT_$"] == ""
    assert report["rows_out"][0]["LESSON"] == row["LESSON"]
    text = render_report({**report, "path": "memory", "dry_run": True, "state": "ok", "message": ""})
    assert "STATUS stays OPEN" in text
    assert "not an exit and is not written" in text
    assert "Unrealized mark +$5.00" in text
    assert "(blank IDEA)" in text
    assert "Themes are the IDEA column." in text
    assert report["scorecard"]["open_pl"] == 10.0
    assert report["scorecard"]["closed_pl"] is None
    themes = {theme["idea"]: theme["open_pl"] for theme in report["scorecard"]["themes"]}
    assert themes["(blank IDEA)"] == 5.0
    assert themes["power demand"] == 5.0


def test_quote_failure_leaves_that_row_unchanged(tmp_path):
    path = tmp_path / "journal.csv"
    good = make_row(ID="1", TICKER="AAA")
    bad = make_row(ID="2", TICKER="BBB", IDEA="rates")
    dump_csv(path, [good, bad])

    def fetcher(symbol):
        if symbol == "BBB":
            raise QuoteError("No closing quote for BBB")
        return closing(8.50)

    assert main(["--journal", str(path), "--write"], environ={}, fetcher=fetcher) == 0
    rows = read_csv(path)
    assert rows[0]["STATUS"] == "STOP"
    assert rows[0]["EXIT_PRICE"] == "8.50"
    assert rows[1] == {name: bad[name] for name in COLUMNS}
    text = Path(path).read_text(encoding="utf-8")
    assert "BBB" in text
    assert rows[1]["RESULT_$"] == ""
    assert rows[1]["EXIT_PRICE"] == ""


def test_quote_failure_text_invents_nothing():
    def fetcher(symbol):
        raise QuoteError("No closing quote for AAA")

    report = evaluate_journal(COLUMNS, [make_row()], fetcher)
    assert report["updates"] == {}
    text = render_report({**report, "path": "memory", "dry_run": True, "state": "ok", "message": ""})
    assert "QUOTE FAILED: No closing quote for AAA" in text
    assert "No price and no result were invented." in text
    assert "Closed paper P/L: n/a" in text
    assert "Open paper P/L: n/a" in text


def test_bare_price_and_unsourced_quote_are_rejected():
    bare = evaluate_journal(COLUMNS, [make_row()], lambda symbol: 8.50)
    assert bare["updates"] == {}
    assert "last price is not a close" in bare["quote_failures"][0].lower()

    unsourced = evaluate_journal(
        COLUMNS,
        [make_row()],
        lambda symbol: {"close": 8.50, "time": "2026-11-26 00:00 ET"},
    )
    assert unsourced["updates"] == {}
    assert "no source" in unsourced["quote_failures"][0]


def test_blank_entry_records_the_close_and_not_a_result():
    row = make_row(ENTRY="")
    report = evaluate_journal(COLUMNS, [row], prices_for({"AAA": 8.50}))
    written = report["updates"][0]
    assert written["STATUS"] == "STOP"
    assert written["EXIT_PRICE"] == "8.50"
    assert "RESULT_$" not in written
    assert "RESULT_%" not in written
    assert report["rows_out"][0]["ENTRY"] == ""
    assert report["scorecard"]["closed_pl"] is None
    assert any("No P/L was invented" in note for note in report["notes"])


def test_rules_are_flagged_and_no_row_is_opened():
    rows = []
    for number in range(1, 7):
        row = make_row(ID=str(number), TICKER="AAA")
        row["SIZE_$"] = "100.00"
        rows.append(row)
    rows[0]["RISK_%"] = "2.50"
    rows[1]["SIZE_$"] = "12000.00"
    rows[2]["SHARES"] = "100"
    rows[2]["STOP"] = "8.00"
    rows[2]["SIZE_$"] = "1000.00"
    rows[2]["RISK_%"] = "0.50"
    report = evaluate_journal(COLUMNS, rows, prices_for({"AAA": 10.50}))
    assert report["updates"] == {}
    text = "\n".join(report["violations"])
    assert "RISK_% 2.50 exceeds" in text
    assert "computed risk $200.00 is 2.00%" in text
    assert "12000.00" in text or "$13400.00" in text
    assert "No leverage" in text
    assert "OPEN paper positions: 6 (max 5)" in text
    assert "did not open or drop" in text
    assert report["scorecard"]["open_positions"] == 6

    safe = make_row(SHARES="100", STOP="9.00")
    safe["SIZE_$"] = "1000.00"
    safe["RISK_%"] = "1"
    safe_report = evaluate_journal(COLUMNS, [safe], prices_for({"AAA": 10.50}))
    assert safe_report["violations"] == []

    over = make_row(SHARES="100", STOP="8.99")
    over["SIZE_$"] = "1000.00"
    over["RISK_%"] = "1"
    over_report = evaluate_journal(COLUMNS, [over], prices_for({"AAA": 10.50}))
    assert any("1.01%" in flag for flag in over_report["violations"])


def test_forbidden_rows_are_not_marked_or_priced():
    rows = [
        make_row(ID="1", SIDE="SHORT", TICKER="AAA"),
        make_row(ID="2", SIDE="CALL", TICKER="BBB"),
        make_row(ID="3", SIDE="BUY", SHARES="-5", TICKER="CCC"),
        _with(make_row(ID="4", MODE="REAL-LOGGED", TICKER="DDD", STATUS="OPEN", IDEA="logged"), **{"RESULT_$": "15.00"}),
        make_row(ID="5", MODE="LIVE", TICKER="EEE"),
        make_row(ID="6", STATUS="IDEA", TICKER="FFF", IDEA="watchlist"),
        make_row(ID="7", SIDE="SELL", TICKER="GGG", STATUS="OPEN"),
    ]

    def fetcher(symbol):
        if symbol == "GGG":
            return closing(8.50)
        raise AssertionError(symbol)

    report = evaluate_journal(COLUMNS, rows, fetcher)
    assert set(report["updates"]) == {6}
    assert report["updates"][6]["STATUS"] == "STOP"
    assert report["updates"][6]["RESULT_$"] == "-15.00"
    text = render_report({**report, "path": "memory", "dry_run": True, "state": "ok", "message": ""})
    assert "SIDE SHORT is not a long" in text
    assert "SIDE CALL is not a long" in text
    assert "No shorting, no options" in text
    assert "negative" in text
    assert "REAL-LOGGED is a record" in text
    assert "did not place anything" in text
    assert "MODE LIVE is not PAPER or REAL-LOGGED" in text
    assert "IDEA or blank STATUS rows: 1" in text
    assert report["scorecard"]["logged_pl"] == 15.0
    assert report["scorecard"]["closed_pl"] == -15.0
    assert "not in paper P/L" in text


def test_broken_bracket_is_not_marked():
    row = make_row(STOP="11.00", TARGET="9.00")
    report = evaluate_journal(COLUMNS, [row], prices_for({"AAA": 10.50}))
    assert report["updates"] == {}
    assert report["rows_out"][0]["STATUS"] == "OPEN"
    assert any("long STOP must be below ENTRY" in flag for flag in report["violations"])
    assert "Not marked" in report["actions"][0]


def test_scorecard_rates_themes_and_capital():
    rows = [
        _with(
            make_row(
                ID="1",
                TICKER="AAA",
                STATUS="TARGET",
                IDEA="power demand",
                EXIT_PRICE="12.00",
                EXIT_TIME_ET="2026-11-20 00:00 ET",
            ),
            **{"RESULT_$": "20.00", "RESULT_%": "20.00"},
        ),
        _with(
            make_row(
                ID="2",
                TICKER="BBB",
                STATUS="TARGET",
                IDEA="power demand",
                EXIT_PRICE="11.00",
            ),
            **{"RESULT_$": "10.00", "RESULT_%": "10.00"},
        ),
        _with(
            make_row(
                ID="3",
                TICKER="CCC",
                STATUS="STOP",
                IDEA="rates",
                EXIT_PRICE="9.40",
            ),
            **{"RESULT_$": "-6.00", "RESULT_%": "-6.00"},
        ),
        _with(
            make_row(ID="4", TICKER="DDD", STATUS="STOP", IDEA="rates"),
            **{"RESULT_$": "0.00", "RESULT_%": "0.00"},
        ),
        make_row(ID="5", TICKER="EEE", STATUS="OPEN", IDEA="rates"),
    ]
    calls = []

    def fetcher(symbol):
        calls.append(symbol)
        return closing(10.50)

    report = evaluate_journal(COLUMNS, rows, fetcher)
    assert calls == ["EEE"]
    score = report["scorecard"]
    assert score["closed_pl"] == 24.0
    assert score["open_pl"] == 5.0
    assert score["wins"] == 2
    assert score["losses"] == 1
    assert score["scratches"] == 1
    assert score["win_rate"] == 0.5
    assert score["avg_win"] == 15.0
    assert score["avg_loss"] == -6.0
    assert score["best"]["idea"] == "power demand"
    assert score["best"]["result"] == 20.0
    assert score["worst"]["ticker"] == "CCC"
    assert score["worst"]["result"] == -6.0
    assert score["themes"][0]["idea"] == "power demand"
    assert score["themes"][0]["closed_pl"] == 30.0
    assert score["themes"][1]["idea"] == "rates"
    assert score["themes"][1]["closed_pl"] == -6.0
    assert score["themes"][1]["open_pl"] == 5.0
    text = render_report({**report, "path": "memory", "dry_run": True, "state": "ok", "message": ""})
    assert "Win rate: 50.00% (2 win, 1 loss, 1 scratch of 4 closed)" in text
    assert "Average win: +$15.00" in text
    assert "Average loss: -$6.00" in text
    assert "Best idea: power demand (AAA, ID 1) +$20.00" in text
    assert "Worst idea: rates (CCC, ID 3) -$6.00" in text
    assert "power demand: closed +$30.00, open n/a" in text
    assert "rates: closed -$6.00, open +$5.00" in text
    assert "Marked paper equity $10029.00" in text
    assert "not a broker balance" in text


def test_missing_result_column_is_not_written(tmp_path, capsys):
    path = tmp_path / "journal.csv"
    names = [name for name in COLUMNS if name != "RESULT_$"]
    original_row = make_row()
    dump_csv(path, [original_row], names)
    original = path.read_bytes()
    assert main(["--journal", str(path), "--write"], environ={}, fetcher=prices_for({"AAA": 8.50})) == 1
    output = capsys.readouterr().out
    assert path.read_bytes() == original
    assert "missing column" in output
    assert "EXIT_PRICE=8.50" in output
    assert "Journal not written" in output


def test_bad_csv_and_conflicting_flags(tmp_path, capsys):
    path = tmp_path / "journal.csv"
    path.write_text("ID,TICKER\nonly-one\n", encoding="utf-8")
    assert main(["--journal", str(path)], environ={}, fetcher=prices_for({})) == 1
    assert "columns" in capsys.readouterr().err

    assert main(["--write", "--dry-run", "--journal", str(path)], environ={}, fetcher=prices_for({})) == 2
    assert resolve_journal_path(None, None) == DEFAULT_JOURNAL_PATH
    assert resolve_journal_path(None, {"PAPER_JOURNAL": str(path)}) == str(path)
    assert resolve_journal_path(str(tmp_path / "other.csv"), {"PAPER_JOURNAL": str(path)}) == str(tmp_path / "other.csv")


def test_env_path_and_cli_path(tmp_path, capsys):
    from_env = tmp_path / "env.csv"
    from_cli = tmp_path / "cli.csv"
    dump_csv(from_env, [])
    dump_csv(from_cli, [make_row()])
    original = from_cli.read_bytes()

    def fetcher(symbol):
        raise AssertionError(symbol)

    assert main([], environ={"PAPER_JOURNAL": str(from_env)}, fetcher=fetcher) == 0
    assert str(from_env) in capsys.readouterr().out

    assert main([str(from_cli), "--dry-run"], environ={"PAPER_JOURNAL": str(from_env)}, fetcher=prices_for({"AAA": 10.50})) == 0
    output = capsys.readouterr().out
    assert str(from_cli) in output
    assert "STATUS stays OPEN" in output
    assert from_cli.read_bytes() == original


def test_no_broker_and_no_portfolio_in_the_module():
    source = Path(__file__).resolve().parents[1].joinpath("paper.py").read_text(encoding="utf-8").lower()
    for banned in (
        "alpaca",
        "schwab",
        "ibkr",
        "place_order",
        "submit_order",
        "api_key",
        "secret",
        "import portfolio",
        "import yfinance",
    ):
        assert banned not in source
        quotes = Path(__file__).resolve().parents[1].joinpath("quotes.py").read_text(encoding="utf-8")
    assert "def fetch_closing_quote" in quotes
    closing_code = quotes.split("def fetch_closing_quote", 1)[1].split('"""', 2)[-1]
    for banned in ("previousClose", "fast_info", "last_price", "currentPrice", "regularMarketPrice"):
        assert banned not in closing_code
