import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from news import (
    DEFAULT_IDEAS_PATH,
    FEEDS,
    IDEA_COLUMNS,
    SUGGESTION_NOTE,
    NewsError,
    fetch_headlines,
    fetch_hour_change,
    main,
    parse_feed_xml,
    resolve_ideas_path,
    resolve_llm_settings,
    validate_scores,
)
from quotes import QuoteError

ET = ZoneInfo("America/New_York")
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=ET)

RSS_OK = """<?xml version="1.0"?>
<rss version="2.0">
  <channel>
    <item>
      <title>Acme beats estimates and raises outlook</title>
      <link>https://example.test/acme-beats</link>
      <pubDate>Wed, 30 Dec 2026 15:30:00 GMT</pubDate>
    </item>
    <item>
      <title>Widget Corp cuts guidance after weak demand</title>
      <link>https://example.test/widget-cuts</link>
      <pubDate>Wed, 30 Dec 2026 14:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

RSS_OTHER = """<?xml version="1.0"?>
<rss version="2.0">
  <channel>
    <item>
      <title>Markets wait on the jobs report</title>
      <link>https://example.test/jobs</link>
      <pubDate>Wed, 30 Dec 2026 16:10:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""

FEEDS_TWO = (
    {"name": "Good Feed", "url": "https://example.test/good.xml"},
    {"name": "Broken Feed", "url": "https://example.test/broken.xml"},
    {"name": "Other Feed", "url": "https://example.test/other.xml"},
)


def fetcher_for(mapping):
    def fetch(url):
        value = mapping[url]
        if isinstance(value, Exception):
            raise value
        return value

    return fetch


def hour_ok(symbol):
    return {
        "symbol": symbol,
        "change_pct": 0.25,
        "prev": 10.00,
        "last": 10.03,
        "prev_time": datetime(2026, 12, 30, 10, 30, tzinfo=ET),
        "time": datetime(2026, 12, 30, 11, 30, tzinfo=ET),
        "source": "yfinance history 1h Close",
    }


def close_ok(symbol):
    return {
        "symbol": symbol,
        "close": 10.00,
        "source": "yfinance history Close",
        "time": datetime(2026, 12, 29, 0, 0, tzinfo=ET),
    }


def scores_payload():
    return {
        "ideas": [
            {
                "headline_id": 1,
                "ticker": "acme",
                "trend": "up",
                "reason": "Beat estimates and raised outlook.",
                "headline": "Acme beats estimates and raises outlook",
                "link": "https://example.test/acme-beats",
            },
            {
                "headline_id": 2,
                "ticker": "WIDG",
                "trend": "DOWN",
                "reason": "Cut guidance after weak demand.",
                "headline": "Widget Corp cuts guidance after weak demand",
                "link": "https://example.test/widget-cuts",
            },
        ]
    }


def test_default_feeds_are_the_verified_public_urls():
    urls = [feed["url"] for feed in FEEDS]
    assert "https://feeds.marketwatch.com/marketwatch/topstories/" in urls
    assert any("100003114" in url for url in urls)
    assert any("10000664" in url for url in urls)
    assert any("feeds.finance.yahoo.com" in url and "GSPC" in url for url in urls)
    assert all(url.startswith("https://") for url in urls)


def test_parse_rss_keeps_title_link_and_time():
    items = parse_feed_xml(RSS_OK, "Good Feed")
    assert items[0]["headline"] == "Acme beats estimates and raises outlook"
    assert items[0]["link"] == "https://example.test/acme-beats"
    assert items[0]["published"] == datetime(2026, 12, 30, 10, 30, tzinfo=ET)


def test_failed_feed_is_reported_and_others_still_run():
    mapping = {
        "https://example.test/good.xml": RSS_OK,
        "https://example.test/broken.xml": NewsError("HTTP 404"),
        "https://example.test/other.xml": RSS_OTHER,
    }
    result = fetch_headlines(FEEDS_TWO, fetcher_for(mapping), now=NOW)
    assert [row["headline"] for row in result["headlines"]] == [
        "Acme beats estimates and raises outlook",
        "Widget Corp cuts guidance after weak demand",
        "Markets wait on the jobs report",
    ]
    assert result["failures"] == ["Broken Feed: HTTP 404"]
    assert result["headlines"][0]["age"] == "90 min" or result["headlines"][0]["age"] == "1.5 h"
    assert result["headlines"][0]["published_et"] == "2026-12-30 10:30 ET"


def test_empty_or_invalid_xml_is_a_feed_failure():
    with pytest.raises(NewsError, match="could not be parsed"):
        parse_feed_xml("<html>nope", "Bad")
    with pytest.raises(NewsError, match="no headlines"):
        parse_feed_xml("<rss><channel></channel></rss>", "Empty")


def test_validate_scores_keeps_good_items_and_drops_bad_ones():
    headlines = fetch_headlines(
        ({"name": "Good Feed", "url": "https://example.test/good.xml"},),
        fetcher_for({"https://example.test/good.xml": RSS_OK}),
        now=NOW,
    )["headlines"]
    payload = {
        "ideas": [
            scores_payload()["ideas"][0],
            {"ticker": "ACME", "trend": "SIDEWAYS", "reason": "no", "headline_id": 1},
            {"ticker": "NOT A TICKER", "trend": "UP", "reason": "bad symbol", "headline_id": 1},
            {
                "ticker": "ACME",
                "trend": "UP",
                "reason": "Invented headline.",
                "headline": "This headline was never fetched",
                "link": "https://example.test/missing",
            },
            {
                "ticker": "WIDG",
                "trend": "DOWN",
                "reason": "Line one\nLine two",
                "headline_id": 2,
            },
            "not-an-object",
        ]
    }
    checked = validate_scores(payload, headlines)
    assert len(checked["ideas"]) == 1
    assert checked["ideas"][0]["ticker"] == "ACME"
    assert checked["ideas"][0]["trend"] == "UP"
    assert checked["ideas"][0]["published_et"] == "2026-12-30 10:30 ET"
    assert any("SIDEWAYS" in item or "not UP or DOWN" in item for item in checked["dropped"])
    assert any("not a valid symbol" in item for item in checked["dropped"])
    assert any("do not match a fetched headline" in item for item in checked["dropped"])
    assert any("one line" in item for item in checked["dropped"])
    assert any("not an object" in item for item in checked["dropped"])


def test_validate_scores_rejects_unknown_schema():
    with pytest.raises(NewsError, match="ideas list"):
        validate_scores({"state": "ok"}, [])
    with pytest.raises(NewsError, match="not valid JSON"):
        validate_scores("not json", [])


def test_no_key_lists_headlines_unscored_and_does_not_write(tmp_path, capsys):
    path = tmp_path / "news-ideas.csv"
    mapping = {
        "https://example.test/good.xml": RSS_OK,
        "https://example.test/broken.xml": NewsError("HTTP 500"),
        "https://example.test/other.xml": RSS_OTHER,
    }

    def llm_caller(settings, prompt):
        raise AssertionError("LLM must not be called without a key")

    code = main(
        ["--ideas", str(path), "--dry-run"],
        environ={},
        feed_fetcher=fetcher_for(mapping),
        llm_caller=llm_caller,
        hour_fetcher=lambda symbol: (_ for _ in ()).throw(AssertionError(symbol)),
        closer=lambda symbol: (_ for _ in ()).throw(AssertionError(symbol)),
        now=NOW,
        feeds=FEEDS_TWO,
    )
    output = capsys.readouterr().out
    assert code == 0
    assert "No AI key set" in output
    assert "Set LLM_API_KEY" in output
    assert "Headlines are listed unscored. No scores were invented." in output
    assert "Acme beats estimates and raises outlook" in output
    assert "https://example.test/acme-beats" in output
    assert "published 2026-12-30 10:30 ET" in output
    assert "Broken Feed: HTTP 500" in output
    assert "AI summaries can be wrong" in output
    assert "15 or more minutes behind" in output
    assert "Dry run. Ideas file not written." in output
    assert not path.exists()


def test_imported_scores_write_dated_rows_and_price_check(tmp_path, capsys):
    ideas_path = tmp_path / "news-ideas.csv"
    scores_path = tmp_path / "scores.json"
    scores_path.write_text(json.dumps(scores_payload()), encoding="utf-8")
    mapping = {"https://example.test/good.xml": RSS_OK}

    def hour_fetcher(symbol):
        if symbol == "ACME":
            return hour_ok(symbol)
        return {
            "symbol": symbol,
            "change_pct": -0.40,
            "prev": 20.00,
            "last": 19.92,
            "prev_time": datetime(2026, 12, 30, 10, 30, tzinfo=ET),
            "time": datetime(2026, 12, 30, 11, 30, tzinfo=ET),
            "source": "yfinance history 1h Close",
        }

    code = main(
        ["--ideas", str(ideas_path), "--scores-json", str(scores_path)],
        environ={},
        feed_fetcher=fetcher_for(mapping),
        llm_caller=lambda settings, prompt: (_ for _ in ()).throw(AssertionError("llm")),
        hour_fetcher=hour_fetcher,
        closer=close_ok,
        now=NOW,
        feeds=({"name": "Good Feed", "url": "https://example.test/good.xml"},),
    )
    output = capsys.readouterr().out
    assert code == 0
    assert "ACME UP" in output
    assert "WIDG DOWN" in output
    assert "confirmed: last hour +0.25%" in output
    assert "confirmed: last hour -0.40%" in output
    assert "Suggestion only" in output
    assert "trade-journal.csv was not changed" in output
    text = ideas_path.read_text(encoding="utf-8")
    assert text.splitlines()[0] == ",".join(IDEA_COLUMNS)
    assert "ACME" in text
    assert SUGGESTION_NOTE in text
    assert "yfinance history 1h Close" in text


def test_price_check_failure_does_not_invent_a_price(tmp_path, capsys):
    ideas_path = tmp_path / "news-ideas.csv"
    scores_path = tmp_path / "scores.json"
    scores_path.write_text(json.dumps({"ideas": [scores_payload()["ideas"][0]]}), encoding="utf-8")

    def hour_fetcher(symbol):
        raise QuoteError(f"No hour change for {symbol}")

    def closer(symbol):
        raise QuoteError(f"No closing quote for {symbol}")

    code = main(
        ["--ideas", str(ideas_path), "--scores-json", str(scores_path), "--dry-run"],
        environ={},
        feed_fetcher=fetcher_for({"https://example.test/good.xml": RSS_OK}),
        hour_fetcher=hour_fetcher,
        closer=closer,
        now=NOW,
        feeds=({"name": "Good Feed", "url": "https://example.test/good.xml"},),
    )
    output = capsys.readouterr().out
    assert code == 0
    assert "price check failed" in output
    assert "No price invented." in output
    assert "10.00" not in output


def test_hour_check_falls_back_to_labeled_close(tmp_path, capsys):
    scores_path = tmp_path / "scores.json"
    scores_path.write_text(json.dumps({"ideas": [scores_payload()["ideas"][0]]}), encoding="utf-8")

    def hour_fetcher(symbol):
        raise QuoteError(f"No hour change for {symbol}")

    code = main(
        ["--scores-json", str(scores_path), "--dry-run", "--ideas", str(tmp_path / "ideas.csv")],
        environ={},
        feed_fetcher=fetcher_for({"https://example.test/good.xml": RSS_OK}),
        hour_fetcher=hour_fetcher,
        closer=close_ok,
        now=NOW,
        feeds=({"name": "Good Feed", "url": "https://example.test/good.xml"},),
    )
    output = capsys.readouterr().out
    assert code == 0
    assert "hour check failed" in output
    assert "last completed close 10.00" in output
    assert "yfinance history Close" in output
    assert "hour check was not applied" in output


def test_llm_key_is_used_and_never_printed(tmp_path, capsys):
    scores = json.dumps(scores_payload())
    seen = {}

    def llm_caller(settings, prompt):
        seen["key"] = settings["key"]
        seen["key_name"] = settings["key_name"]
        seen["prompt"] = prompt
        return scores

    code = main(
        ["--ideas", str(tmp_path / "ideas.csv"), "--dry-run"],
        environ={"OPENAI_API_KEY": "sk-test-do-not-print"},
        feed_fetcher=fetcher_for({"https://example.test/good.xml": RSS_OK}),
        llm_caller=llm_caller,
        hour_fetcher=hour_ok,
        closer=close_ok,
        now=NOW,
        feeds=({"name": "Good Feed", "url": "https://example.test/good.xml"},),
    )
    captured = capsys.readouterr()
    assert code == 0
    assert seen["key"] == "sk-test-do-not-print"
    assert seen["key_name"] == "OPENAI_API_KEY"
    assert "Acme beats estimates" in seen["prompt"]
    assert "sk-test-do-not-print" not in captured.out
    assert "sk-test-do-not-print" not in captured.err
    assert "LLM via OPENAI_API_KEY" in captured.out


def test_llm_failure_does_not_invent_scores(tmp_path, capsys):
    def llm_caller(settings, prompt):
        raise NewsError("LLM HTTP 401 from OPENAI_API_KEY")

    code = main(
        ["--ideas", str(tmp_path / "ideas.csv")],
        environ={"LLM_API_KEY": "hidden"},
        feed_fetcher=fetcher_for({"https://example.test/good.xml": RSS_OK}),
        llm_caller=llm_caller,
        now=NOW,
        feeds=({"name": "Good Feed", "url": "https://example.test/good.xml"},),
    )
    output = capsys.readouterr().out
    assert code == 1
    assert "LLM HTTP 401" in output
    assert "No scores were invented." in output
    assert "hidden" not in output
    assert not (tmp_path / "ideas.csv").exists()


def test_export_headlines_json(tmp_path, capsys):
    export_path = tmp_path / "headlines.json"
    code = main(
        ["--dry-run", "--export-headlines", str(export_path), "--ideas", str(tmp_path / "ideas.csv")],
        environ={},
        feed_fetcher=fetcher_for({"https://example.test/good.xml": RSS_OK}),
        now=NOW,
        feeds=({"name": "Good Feed", "url": "https://example.test/good.xml"},),
    )
    assert code == 0
    payload = json.loads(export_path.read_text(encoding="utf-8"))
    assert payload["headlines"][0]["headline"] == "Acme beats estimates and raises outlook"
    assert payload["headlines"][0]["link"] == "https://example.test/acme-beats"
    assert "Wrote unscored headlines JSON" in capsys.readouterr().out


def test_refuses_trade_journal_path(tmp_path, capsys):
    journal = tmp_path / "trade-journal.csv"
    journal.write_text("ID,TICKER\n1,AAA\n", encoding="utf-8")
    original = journal.read_bytes()
    code = main(
        ["--ideas", str(journal), "--scores-json", str(tmp_path / "missing.json")],
        environ={},
        feed_fetcher=fetcher_for({"https://example.test/good.xml": RSS_OK}),
        now=NOW,
        feeds=({"name": "Good Feed", "url": "https://example.test/good.xml"},),
    )
    err = capsys.readouterr().err
    assert code == 1
    assert "trade-journal.csv" in err
    assert journal.read_bytes() == original


def test_cli_path_overrides_env(tmp_path):
    cli = tmp_path / "from-cli.csv"
    env = tmp_path / "from-env.csv"
    assert resolve_ideas_path(str(cli), {"NEWS_IDEAS": str(env)}) == str(cli)
    assert resolve_ideas_path(None, {"NEWS_IDEAS": str(env)}) == str(env)
    assert resolve_ideas_path(None, {}) == DEFAULT_IDEAS_PATH


def test_llm_settings_prefer_generic_key_and_hide_nothing_needed():
    assert resolve_llm_settings({}) is None
    settings = resolve_llm_settings(
        {"LLM_API_KEY": "abc", "OPENAI_API_KEY": "other", "LLM_MODEL": "custom-model"}
    )
    assert settings["key_name"] == "LLM_API_KEY"
    assert settings["model"] == "custom-model"
    xai = resolve_llm_settings({"XAI_API_KEY": "x"})
    assert "x.ai" in xai["base"]


def test_hour_change_uses_hourly_closes_only():
    class _Ticker:
        def history(self, *args, **kwargs):
            assert kwargs["interval"] == "1h"
            return [
                {"time": datetime(2026, 12, 30, 10, 30, tzinfo=ET), "close": 10.00},
                {"time": datetime(2026, 12, 30, 11, 30, tzinfo=ET), "close": 10.03},
            ]

        @property
        def fast_info(self):
            raise AssertionError("hour change must not read last price")

    move = fetch_hour_change("AAA", lambda symbol: _Ticker(), now=NOW)
    assert move["change_pct"] == 0.3
    assert move["last"] == 10.03
    assert move["source"] == "yfinance history 1h Close"


def test_hour_change_does_not_invent_when_bars_are_missing():
    class _Ticker:
        def history(self, *args, **kwargs):
            return [{"time": datetime(2026, 12, 30, 11, 30, tzinfo=ET), "close": 10.03}]

    with pytest.raises(QuoteError, match="fewer than two hourly closes"):
        fetch_hour_change("AAA", lambda symbol: _Ticker(), now=NOW)


def test_all_feeds_failed_returns_error(capsys):
    mapping = {
        "https://example.test/good.xml": NewsError("down"),
        "https://example.test/broken.xml": NewsError("down"),
        "https://example.test/other.xml": NewsError("down"),
    }
    code = main(
        ["--dry-run"],
        environ={},
        feed_fetcher=fetcher_for(mapping),
        now=NOW,
        feeds=FEEDS_TWO,
    )
    output = capsys.readouterr().out
    assert code == 1
    assert "No headlines were fetched. Nothing was invented." in output
    assert "Feed failures:" in output


def test_append_keeps_existing_idea_rows(tmp_path):
    ideas_path = tmp_path / "news-ideas.csv"
    scores_path = tmp_path / "scores.json"
    scores_path.write_text(json.dumps({"ideas": [scores_payload()["ideas"][0]]}), encoding="utf-8")
    kwargs = dict(
        environ={},
        feed_fetcher=fetcher_for({"https://example.test/good.xml": RSS_OK}),
        hour_fetcher=hour_ok,
        closer=close_ok,
        now=NOW,
        feeds=({"name": "Good Feed", "url": "https://example.test/good.xml"},),
    )
    assert main(["--ideas", str(ideas_path), "--scores-json", str(scores_path)], **kwargs) == 0
    assert main(["--ideas", str(ideas_path), "--scores-json", str(scores_path)], **kwargs) == 0
    lines = ideas_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3


def test_no_broker_and_no_portfolio_in_the_module():
    source = Path(__file__).resolve().parents[1].joinpath("news.py").read_text(encoding="utf-8").lower()
    for banned in (
        "alpaca",
        "schwab",
        "ibkr",
        "place_order",
        "submit_order",
        "tradingclient",
        "import portfolio",
        "trade-journal.csv was updated",
    ):
        assert banned not in source
    text = Path(__file__).resolve().parents[1].joinpath("news.py").read_text(encoding="utf-8")
    assert "trade-journal.csv" in text
    assert "Does not place orders" in text or "does not place" in text.lower()
    assert "LLM_API_KEY" in text
