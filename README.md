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
| `dashboard.py` | Full report. Opens with value, cost, gain, dividend progress, account mix, and best/worst positions, then one table per account. A failed quote is marked `est.` and valued at its buy price; other symbols still price normally. |
| `tracker.py` | Live gain and loss for the combined book. Stops if any quote fails, so the total is not a partial sum. |
| `screener.py` | Covered calls. Defaults: 100 shares, strike 10% above the price, premium estimate 2%. Optional minimum price and dividend. Flags or environment variables change the rules. |
| `alerts.py` | One alert per symbol. Up 10% or more, or down 5% or more, by default. Smaller moves are shown once and are not copied onto the watch list. |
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

## Dashboard

`python dashboard.py` prints the snapshot first, then each account as a table
with allocation and dividend income. Covered-call premiums are an estimate of
2% of the share price, not a live option quote. The trade journal, including
the AAOI note, stays at the bottom.

If Yahoo Finance does not return a price, that row uses the buy price and is
labeled `est.` The reason is printed under the header. One failed symbol does
not drop the rest of the book. A holding or trade row that cannot be read is
skipped and named in the report.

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

## Screener and alerts

Defaults match the original rules. A flag wins over an environment variable,
and an environment variable wins over the default.

```bash
python screener.py --min-shares 50 --strike-buffer 1.05 --premium-rate 0.015 --min-price 5 --min-annual-dividend 1
python alerts.py --up 8 --down -3
```

| Variable | Default | Meaning |
|----------|---------|---------|
| `SCREEN_MIN_SHARES` | 100 | Shares required for a covered call |
| `SCREEN_STRIKE_BUFFER` | 1.10 | Suggested strike as a multiple of the price |
| `SCREEN_PREMIUM_RATE` | 0.02 | Estimated premium as a fraction of the price |
| `SCREEN_MIN_PRICE` | unset | Also require the price to be at least this |
| `SCREEN_MIN_ANNUAL_DIVIDEND` | unset | Also require the stored annual dividend per share |
| `ALERT_UP_THRESHOLD` | 10 | Percent gain that raises an alert |
| `ALERT_DOWN_THRESHOLD` | -5 | Percent loss that raises an alert |

Each symbol is screened or alerted once. A repeated symbol is named as a
duplicate and skipped. Alerts already listed in a `suppress` set are not
emitted again. A bad holding or a missing price is reported, and the rest of
the book still runs.

## Tests

The tests mock quote lookups and do not need a network connection.

```bash
python -m pytest
```

## Secrets

Do not commit API keys, tokens, or `.env` files. This project does not read a
market-data key. If a script later needs one, read it from an environment
variable and keep the value off git. `.gitignore` already ignores `.env`.
