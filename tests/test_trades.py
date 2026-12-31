import pytest

from trades import line_total, main, render_trades, summarize_trades


def test_line_total_rounds_to_cents():
    assert line_total({"shares": 0.003, "price": 10}) == 0.03
    assert line_total({"shares": 2.5, "price": 4}) == 10


def test_summary_adds_premium_into_net_cash_flow():
    rows = [
        {"date": "2026-01-01", "type": "BUY", "stock": "AAA", "shares": 10, "price": 2, "account": "Roth IRA"},
        {"date": "2026-01-02", "type": "SELL", "stock": "AAA", "shares": 5, "price": 3, "account": "Roth IRA"},
        {"date": "2026-01-03", "type": "COVERED CALL", "stock": "AAA", "shares": 100, "price": 0.5, "account": "Roth IRA"},
        {"date": "2026-01-04", "type": "NOTE", "stock": "AAA", "shares": 1, "price": 1, "account": "Roth IRA"},
    ]
    report = summarize_trades(rows)
    assert report["total_bought"] == 20
    assert report["total_sold"] == 15
    assert report["total_premium"] == 50
    assert report["net_cash_flow"] == 45
    assert report["trading_cash_flow"] == -5
    assert report["counts"] == {"BUY": 1, "SELL": 1, "COVERED CALL": 1}
    assert report["unknown"][0]["type"] == "NOTE"
    text = render_trades(report)
    assert "NET CASH FLOW:            🟢 $45" in text
    assert "UNRECOGNIZED TYPES:       NOTE" in text


def test_negative_and_incomplete_trades_are_rejected():
    with pytest.raises(ValueError):
        line_total({"shares": -1, "price": 1})
    with pytest.raises(KeyError):
        line_total({"shares": 1})
    with pytest.raises(ValueError):
        line_total({"shares": "x", "price": 1})


def test_main_prints_the_stored_journal(capsys):
    rows = [{"date": "2026-01-15", "type": "BUY", "stock": "EXAMP", "shares": 10, "price": 12.34, "account": "Roth IRA"}]
    assert main(rows) == 0
    output = capsys.readouterr().out
    assert "EXAMP" in output
    assert "NET CASH FLOW:" in output
