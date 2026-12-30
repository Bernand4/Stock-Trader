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
| `quotes.py` | Shared quote lookup used by the live scripts. `fetch_last_price` is the latest price. `fetch_closing_quote` is the daily close, with its source and time. |
| `paper.py` | Paper journal only. Marks open paper longs when a closing quote crosses the stop or target, then prints a scorecard. Dry-run unless `--write`. Does not place orders. |
| `news.py` | Ideas only. Pulls free RSS headlines, optionally scores them with an LLM, and writes suggestions to `news-ideas.csv`. Does not place orders and does not write `trade-journal.csv`. |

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
python paper.py --dry-run
python news.py --dry-run
```

## Paper journal

`paper.py` checks a paper journal. It does not connect to a broker and it cannot submit an order.

The live journal is not in this repo. Pass a CSV path or set `PAPER_JOURNAL`. If neither is set, the script looks at `/workspace/markets/journal/trade-journal.csv`. A missing file or a header-only CSV prints an empty scorecard.

```bash
python paper.py --dry-run
python paper.py /path/to/trade-journal.csv --dry-run
PAPER_JOURNAL=/path/to/trade-journal.csv python paper.py --write
```

Closing prices come from `quotes.fetch_closing_quote`: the Yahoo Finance daily `Close`, with the bar time and the source `yfinance history Close`. A last price or `previousClose` is not labeled as a close. Before 16:00 ET, today's daily bar is skipped because it is still the live print. If no completed close comes back, that row is left unchanged and the report says the quote failed.

For a `PAPER` row with `SIDE` `BUY` or `SELL` (a long, not a short) and `STATUS` `OPEN`:

- a completed close at or below `STOP` writes `STATUS=STOP`
- a completed close at or above `TARGET` writes `STATUS=TARGET`

`EXIT_PRICE` is that close, not a fill at the stop or target. `RESULT_$` and `RESULT_%` use the close, the row's `ENTRY`, and `SHARES`. `LESSON`, `ENTRY`, and the other entry columns are left as they were. `REAL-LOGGED` rows are records only and are not marked. `IDEA` rows are not open positions.

The scorecard shows win rate, average win, average loss, best and worst closed ideas, and P/L by the `IDEA` column (the journal has no separate theme field). Open P/L is an unrealized mark from the close. It is printed and not written as an exit. Both are shown against the $10,000 pretend capital.

The report flags rule breaks and does not add or delete rows to force compliance: $10,000 pretend capital, max 1% risk, max 5 open paper positions, long only, no leverage, no shorting, no options. `MODE` must be `PAPER` or `REAL-LOGGED`. An already-open paper long is still marked from the close when a stop or target is actually crossed. Shorts, options, and `REAL-LOGGED` rows are not marked.

## News headline ideas

`news.py` is a manual command. It pulls free public RSS headlines, shows how
old each one is, and can ask an LLM to score them into ticker / UP or DOWN /
reason rows. It does not place orders, does not connect to a broker, and does
not write `trade-journal.csv`. A scored row is a suggestion only. A paper
entry still goes through the normal process: the 1% risk check,
ENTRY/STOP/TARGET/SIZE/RISK % fields, and the owner's yes.

The default ideas file is `/workspace/markets/journal/news-ideas.csv`. Pass a
path or set `NEWS_IDEAS`. The command refuses `trade-journal.csv`.

```bash
python news.py --dry-run
python news.py --ideas /path/to/news-ideas.csv --dry-run
python news.py --export-headlines /tmp/headlines.json --dry-run
python news.py --scores-json /tmp/scores.json --ideas /path/to/news-ideas.csv
NEWS_IDEAS=/path/to/news-ideas.csv python news.py
```

Feeds, checked on 30 Dec 2026: MarketWatch Top Stories, CNBC Top News, CNBC
Finance, and Yahoo Finance S&P 500 headlines. A feed that fails is named in
the report. The other feeds still run. Free feeds can be 15 or more minutes
behind. Age is measured at scoring time. AI summaries can be wrong.

LLM scoring reads a key only from the environment, in this order:
`LLM_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`, `GROK_API_KEY`. Optional
`LLM_API_BASE` and `LLM_MODEL` override the OpenAI-compatible endpoint and
model. The key is never printed. If no key is set, the command lists the
headlines unscored and does not invent scores or fall back to a keyword
rule. Export the headlines as JSON, score them elsewhere, then import that
JSON with `--scores-json`. Imported and model scores are checked against the
same schema. A malformed item is dropped and named.

When scores exist, each idea gets a price-confirmation cell from Yahoo
hourly closes (`yfinance history 1h Close`): UP needs at least +0.1% over
the last hour, DOWN needs at least -0.1%. If the hour check cannot be done,
the cell says so. A completed daily close may be shown with its source and
time, and is not treated as a last-hour move. No price is invented.

Limits: headlines and summaries only, not full articles; delayed public
feeds; model output can be wrong; no scheduler; no order path.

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

The tests mock quote lookups, RSS fetches, and LLM replies. They do not need a network connection.

```bash
python -m pytest
```

## Secrets

Do not commit API keys, tokens, or `.env` files. Quote scripts do not read a
market-data key. `news.py` reads an LLM key only from `LLM_API_KEY`,
`OPENAI_API_KEY`, `XAI_API_KEY`, or `GROK_API_KEY`, and never prints it.
Keep those values off git. `.gitignore` already ignores `.env`.
