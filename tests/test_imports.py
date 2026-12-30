import importlib

MODULES = [
    "alerts",
    "dashboard",
    "dividends",
    "news",
    "paper",
    "portfolio",
    "quotes",
    "screener",
    "tracker",
    "trades",
]


def test_import_does_not_print_or_fetch(capsys):
    for name in MODULES:
        importlib.import_module(name)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
