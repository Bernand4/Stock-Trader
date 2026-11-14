import pytest

from alerts import build_alerts, classify_change, evaluate_position, main, render_alerts


def test_classify_boundaries():
    assert classify_change(10)[0] == "gainer"
    assert classify_change(9.99)[0] == "steady"
    assert classify_change(-5)[0] == "watch"
    assert classify_change(-4.99)[0] == "soft"
    assert classify_change(0)[0] == "flat"
    assert "Holding Steady" in classify_change(1)[1]
    assert "Unchanged" in classify_change(0)[1]
    assert "Inside the watch band" in classify_change(-4.99)[1]
    assert "Watch Closely" in classify_change(-5)[1]


def test_evaluate_signs_the_percent():
    up = evaluate_position("AAA", 10, 11)
    down = evaluate_position("BBB", 10, 9)
    assert up["pct_change"] == 10
    assert up["signed_change"] == "+10.0%"
    assert down["signed_change"] == "-10.0%"
    assert down["category"] == "watch"


def test_summary_buckets_and_the_all_clear_line():
    holdings = {
        "AAA": {"buy_price": 10},
        "BBB": {"buy_price": 10},
        "CCC": {"buy_price": 10},
    }
    report = build_alerts(holdings, {"AAA": 12, "BBB": 10.5, "CCC": 9})
    assert report["buckets"] == {
        "gainer": ["AAA"],
        "watch": ["CCC"],
        "steady": ["BBB"],
        "flat": [],
        "soft": [],
    }
    text = render_alerts(report)
    assert "Big Gainers:  AAA" in text
    assert "Watch List:   CCC" in text
    assert "Holding Steady: BBB" in text
    assert "All positions within normal range" not in text

    quiet = build_alerts({"BBB": {"buy_price": 10}}, {"BBB": 10.5})
    assert "All positions within normal range" in render_alerts(quiet)


def test_missing_price_is_an_error_and_main_can_stay_offline(capsys):
    report = build_alerts({"AAA": {"buy_price": 10}, "BBB": {"buy_price": 10}}, {"AAA": 11, "BBB": None})
    assert report["errors"] == [{"symbol": "BBB", "error": "no price"}]
    assert [row["symbol"] for row in report["rows"]] == ["AAA"]

    code = main(
        {"AAA": {"buy_price": 10}},
        {"AAA": 10},
        fetcher=lambda symbol: (_ for _ in ()).throw(AssertionError("network")),
    )
    assert code == 0
    assert "AAA" in capsys.readouterr().out


def test_small_loss_is_not_a_second_watch_alert():
    report = build_alerts({"AAA": {"buy_price": 10}}, {"AAA": 9.8})
    assert report["buckets"]["soft"] == ["AAA"]
    assert report["buckets"]["watch"] == []
    assert report["alerts"] == []
    text = render_alerts(report)
    assert "Watch List" not in text
    assert "Within range: AAA" in text
    assert "All positions within normal range" in text
    assert text.count("\nAAA\n") == 1


def test_custom_thresholds_and_environment():
    from alerts import ThresholdError, resolve_thresholds

    default = build_alerts({"AAA": {"buy_price": 10}}, {"AAA": 10.5})
    tighter = build_alerts({"AAA": {"buy_price": 10}}, {"AAA": 10.5}, up=5)
    assert default["buckets"]["steady"] == ["AAA"]
    assert tighter["alerts"][0]["category"] == "gainer"

    watched = build_alerts({"BBB": {"buy_price": 10}}, {"BBB": 9.7}, down=-2)
    inside = build_alerts({"BBB": {"buy_price": 10}}, {"BBB": 9.9}, down=-2)
    assert watched["buckets"]["watch"] == ["BBB"]
    assert inside["buckets"]["soft"] == ["BBB"]

    up, down = resolve_thresholds(environ={"ALERT_UP_THRESHOLD": "8", "ALERT_DOWN_THRESHOLD": ""})
    assert (up, down) == (8.0, -5.0)
    with pytest.raises(ThresholdError, match="ALERT_UP_THRESHOLD"):
        resolve_thresholds(environ={"ALERT_UP_THRESHOLD": "ten"})
    with pytest.raises(ThresholdError, match="negative"):
        resolve_thresholds(down=3)


def test_duplicate_symbol_is_alerted_once_and_can_be_suppressed():
    positions = [
        {"symbol": "aaa", "buy_price": 10},
        {"symbol": "AAA", "buy_price": 30},
        {"symbol": "BBB", "buy_price": 10},
    ]
    prices = {"AAA": 13, "BBB": 8}
    report = build_alerts(positions, prices)
    assert [row["symbol"] for row in report["rows"]] == ["AAA", "BBB"]
    assert report["errors"] == [{"symbol": "AAA", "error": "duplicate symbol"}]
    assert [row["symbol"] for row in report["alerts"]] == ["AAA", "BBB"]
    text = render_alerts(report)
    body, summary = text.split("ALERT SUMMARY")
    assert body.count("Buy Price") == 2
    assert "duplicate symbol" in body
    assert summary.count("AAA") == 1
    assert summary.count("BBB") == 1

    suppressed = build_alerts(positions, prices, suppress=["aaa"])
    assert [row["symbol"] for row in suppressed["rows"]] == ["BBB"]
    assert suppressed["suppressed"] == ["AAA"]
    assert "Already reported: AAA" in render_alerts(suppressed)


def test_bad_holding_does_not_block_the_next_symbol():
    report = build_alerts(
        {"BAD": {"buy_price": 0}, "AAA": {"buy_price": 10}, "": {"buy_price": 10}},
        {"BAD": 1, "AAA": 11},
    )
    assert [row["symbol"] for row in report["rows"]] == ["AAA"]
    assert {error["symbol"] for error in report["errors"]} == {"BAD", ""}


def test_cli_threshold_and_invalid_flag(capsys):
    code = main(
        {"AAA": {"buy_price": 10}},
        {"AAA": 10.5},
        argv=["--up", "5"],
        environ={},
    )
    assert code == 0
    assert "Consider Covered Call" in capsys.readouterr().out

    code = main({"AAA": {"buy_price": 10}}, {"AAA": 10}, argv=["--down", "3"])
    assert code == 2
    code = main({"AAA": {"buy_price": 10}}, {"AAA": 10}, argv=["--up", "high"])
    assert code == 2


def test_main_fails_when_every_quote_fails(capsys):
    code = main({"AAA": {"buy_price": 10}}, {"AAA": None})
    assert code == 1
    assert "no price" in capsys.readouterr().out
