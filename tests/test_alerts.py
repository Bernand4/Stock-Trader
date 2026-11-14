from alerts import build_alerts, classify_change, evaluate_position, main, render_alerts


def test_classify_boundaries():
    assert classify_change(10)[0] == "gainer"
    assert classify_change(9.99)[0] == "steady"
    assert classify_change(-5)[0] == "watch"
    assert classify_change(-4.99)[0] == "watch"
    assert classify_change(0)[0] == "watch"
    assert "Holding Steady" in classify_change(1)[1]
    assert "Monitor Position" in classify_change(0)[1]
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
    assert report["buckets"] == {"gainer": ["AAA"], "watch": ["CCC"], "steady": ["BBB"]}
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


def test_main_fails_when_every_quote_fails(capsys):
    code = main({"AAA": {"buy_price": 10}}, {"AAA": None})
    assert code == 1
    assert "no price" in capsys.readouterr().out
