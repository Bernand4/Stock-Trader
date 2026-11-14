# Bernie's Stock-Trader

Personal Python tools for two accounts: a Roth IRA and an individual brokerage.
The scripts price the current book, estimate covered-call income, track dividends
against a monthly goal, and keep a trade journal. Holdings and trades live in
`portfolio.py`. Market prices come from Yahoo Finance through
[yfinance](https://github.com/ranaroussi/yfinance). No API key is required.

`funding_flow_explainer.md` is a separate educational note. The trading scripts
do not use it.

## Scripts

| File | What it does |
|------|----------------|
| `portfolio.py` | Holdings, trade history, dividend goal ($25/month), and the 100-share covered-call minimum. Running it prints the book. `portfolio` is both accounts combined. |
| `dashboard.py` | Full report: each account, covered calls, dividend goal, and the trade journal. A failed quote is valued at its buy price. |
| `tracker.py` | Live gain and loss for the combined book. Stops if any quote fails, so the total is not a partial sum. |
| `screener.py` | Covered calls. Eligible at 100 shares. Suggested strike is 10% above the price. Premium estimate is 2% of the share price. |
| `alerts.py` | Compares the last price with cost. Up 10% or more, or down 5% or more, is called out. A flat or smaller loss is still listed to watch. |
| `dividends.py` | Annual, quarterly, and monthly income from the dividends stored on each holding, versus the $25 monthly goal. |
| `trades.py` | Trade log. Net cash flow is sells plus covered-call premium, minus buys. |
| `quotes.py` | Shared quote lookup used by the live scripts. |

## Holdings

These are the current books. Dollar values are computed when you run a script.

Roth IRA:

| Symbol | Shares | Buy price | Annual dividend / share |
|--------|--------|-----------|-------------------------|
| SCHD | 186.14 | $27.08 | $1.12 |
| VZ | 100 | $47.13 | $2.66 |
| NVDA | 12 | $217.64 | $0.016 |
| CIFR | 25 | $22.94 | $0.00 |

Individual brokerage:

| Symbol | Shares | Buy price | Annual dividend / share |
|--------|--------|-----------|-------------------------|
| XOM | 28.6 | $123.44 | $3.96 |
| CBAS | 5 | $241.00 | $0.00 |
| WDC | 4 | $420.10 | $0.00 |

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` lists yfinance (quotes) and pytest (the offline test suite).

## Run

From the repository root:

```bash
python dashboard.py
python tracker.py
python screener.py
python alerts.py
python dividends.py
python trades.py
python portfolio.py
```

## Tests

The tests mock quote lookups and do not need a network connection.

```bash
python -m pytest
```

## Secrets

Do not commit API keys, tokens, or `.env` files. This project does not read a
market-data key. If a script later needs one, read it from an environment
variable and keep the value off git. `.gitignore` already ignores `.env`.
