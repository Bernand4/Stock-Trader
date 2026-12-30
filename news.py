"""Ideas-only news-headline scorer.

Pulls free public RSS headlines, optionally asks an LLM to score them into
ticker / UP or DOWN / reason rows, and writes those rows to a separate ideas
file. This module does not place, route, or submit orders. There is no broker
client and no order API.

A scored row is a suggestion only. A paper entry still goes through the
normal process: the 1% risk check, ENTRY / STOP / TARGET / SIZE / RISK %
fields, and the owner's yes. This file is not trade-journal.csv.

If no LLM key is set, headlines are listed unscored. Scores are never faked
and a keyword heuristic is not used as a stand-in for the model. Scores
produced elsewhere can be imported from JSON and are checked against the
same schema.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import sys
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from quotes import EASTERN, QuoteError, fetch_closing_quote, normalize_symbol

DEFAULT_IDEAS_PATH = "/workspace/markets/journal/news-ideas.csv"
ENV_IDEAS = "NEWS_IDEAS"
TRADE_JOURNAL_NAME = "trade-journal.csv"
USER_AGENT = "StockTraderIdeas/1.0 (ideas-only; no orders)"
FETCH_TIMEOUT = 20
HOUR_MOVE_PCT = 0.1
HOUR_SOURCE = "yfinance history 1h Close"
CLOSE_CONFIRM_SOURCE = "yfinance history Close"
SUGGESTION_NOTE = (
    "Suggestion only. A paper entry still goes through the normal process: "
    "1% risk check, ENTRY/STOP/TARGET/SIZE/RISK % fields, and the owner's yes. "
    "This row is not an order and is not written to trade-journal.csv."
)
AI_WARNING = "AI summaries can be wrong. Headlines and reasons are not verified."
DELAY_NOTE = (
    "Free RSS feeds can be 15 or more minutes behind. Age is measured at scoring time."
)

# Verified live on 2026-12-30. Dead Yahoo HTML RSS paths are not listed.
FEEDS = (
    {
        "name": "MarketWatch Top Stories",
        "url": "https://feeds.marketwatch.com/marketwatch/topstories/",
    },
    {
        "name": "CNBC Top News",
        "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
    },
    {
        "name": "CNBC Finance",
        "url": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=10000664",
    },
    {
        "name": "Yahoo Finance S&P 500",
        "url": "https://feeds.finance.yahoo.com/rss/2.0/headline?s=%5EGSPC&region=US&lang=en-US",
    },
)

IDEA_COLUMNS = (
    "DATE_ET",
    "TICKER",
    "TREND",
    "REASON",
    "HEADLINE",
    "LINK",
    "PUBLISHED_ET",
    "AGE",
    "PRICE_CHECK",
    "PRICE",
    "PRICE_SOURCE",
    "PRICE_TIME",
    "NOTE",
)

KEY_ENV_ORDER = ("LLM_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY", "GROK_API_KEY")
OPENAI_BASE = "https://api.openai.com/v1"
XAI_BASE = "https://api.x.ai/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_XAI_MODEL = "grok-2-latest"

class NewsError(ValueError):
    """Headlines, scores, or the ideas file could not be handled."""


def resolve_ideas_path(cli_path: str | None, environ: dict | None) -> str:
    """CLI path, then ``NEWS_IDEAS``, then the default ideas path."""
    if cli_path is not None and str(cli_path).strip() != "":
        return str(cli_path).strip()
    if environ is not None:
        raw = environ.get(ENV_IDEAS)
        if raw is not None and str(raw).strip() != "":
            return str(raw).strip()
    return DEFAULT_IDEAS_PATH


def is_trade_journal_path(path: str) -> bool:
    name = os.path.basename(os.path.abspath(path)).lower()
    return name == TRADE_JOURNAL_NAME


def _as_eastern(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=EASTERN)
    return moment.astimezone(EASTERN)


def format_et(moment: datetime) -> str:
    return _as_eastern(moment).strftime("%Y-%m-%d %H:%M ET")


def format_age(published: datetime | None, now: datetime) -> str:
    if published is None:
        return "published time missing"
    delta = _as_eastern(now) - _as_eastern(published)
    seconds = int(delta.total_seconds())
    if seconds < 0:
        return "published time is in the future"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes / 60
    if hours < 48:
        shown = f"{hours:.1f}".rstrip("0").rstrip(".")
        return f"{shown} h"
    days = hours / 24
    shown = f"{days:.1f}".rstrip("0").rstrip(".")
    return f"{shown} d"


def parse_published(raw) -> datetime | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(EASTERN)


def _local(tag: str) -> str:
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    return tag


def _child_text(element, names: tuple[str, ...]) -> str:
    wanted = set(names)
    for child in list(element):
        if _local(child.tag) in wanted:
            text = "".join(child.itertext()).strip()
            if text:
                return text
            href = (child.get("href") or "").strip()
            if href:
                return href
    return ""


def _item_link(element) -> str:
    link = _child_text(element, ("link",))
    if link:
        return link
    for child in list(element):
        if _local(child.tag) == "link":
            href = (child.get("href") or "").strip()
            if href:
                return href
    guid = _child_text(element, ("guid", "id"))
    if guid.startswith("http://") or guid.startswith("https://"):
        return guid
    return ""


def parse_feed_xml(xml_text: str, feed_name: str) -> list[dict]:
    """Parse RSS or Atom XML into headline dicts. Raises NewsError on bad XML."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise NewsError(f"{feed_name}: feed body is empty")
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise NewsError(f"{feed_name}: feed XML could not be parsed: {exc}") from exc
    items = []
    for element in root.iter():
        local = _local(element.tag)
        if local not in {"item", "entry"}:
            continue
        title = _child_text(element, ("title",))
        link = _item_link(element)
        published_raw = _child_text(element, ("pubDate", "published", "updated", "date"))
        published = parse_published(published_raw)
        if not title:
            continue
        items.append(
            {
                "feed": feed_name,
                "headline": " ".join(title.split()),
                "link": link,
                "published": published,
                "published_raw": published_raw,
            }
        )
    if not items:
        raise NewsError(f"{feed_name}: feed had no headlines")
    return items


def default_fetch_xml(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
            raw = response.read()
            charset = response.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        raise NewsError(f"HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise NewsError(f"fetch failed: {exc.reason}") from exc
    except TimeoutError as exc:
        raise NewsError("fetch timed out") from exc
    except OSError as exc:
        raise NewsError(f"fetch failed: {exc}") from exc
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def fetch_headlines(feeds=None, fetcher=None, now=None) -> dict:
    """Fetch each feed. A failed feed is recorded; the others still run."""
    chosen = list(FEEDS if feeds is None else feeds)
    getter = default_fetch_xml if fetcher is None else fetcher
    moment = _as_eastern(now) if now is not None else datetime.now(EASTERN)
    headlines = []
    failures = []
    seen_links = set()
    seen_titles = set()
    for feed in chosen:
        name = feed["name"]
        url = feed["url"]
        try:
            xml_text = getter(url)
            items = parse_feed_xml(xml_text, name)
        except NewsError as exc:
            failures.append(f"{name}: {exc}")
            continue
        except Exception as exc:
            failures.append(f"{name}: {exc}")
            continue
        kept = 0
        for item in items:
            link_key = item["link"].strip()
            title_key = item["headline"].strip().lower()
            if link_key and link_key in seen_links:
                continue
            if not link_key and title_key in seen_titles:
                continue
            if link_key:
                seen_links.add(link_key)
            seen_titles.add(title_key)
            published = item["published"]
            headlines.append(
                {
                    "id": len(headlines) + 1,
                    "feed": name,
                    "headline": item["headline"],
                    "link": item["link"],
                    "published": published,
                    "published_et": format_et(published) if published else "",
                    "age": format_age(published, moment),
                }
            )
            kept += 1
        if kept == 0:
            failures.append(f"{name}: every headline was a duplicate of an earlier feed")
    return {
        "headlines": headlines,
        "failures": failures,
        "feeds_ok": len(chosen) - len(failures),
        "feeds_tried": len(chosen),
        "scored_at": moment,
    }


def _normalize_headline(text: str) -> str:
    return " ".join(str(text).split()).strip().lower()


def _one_line(text: str) -> str:
    return " ".join(str(text).split()).strip()


def _extract_json(payload):
    if isinstance(payload, (dict, list)):
        return payload
    if not isinstance(payload, str):
        raise NewsError(f"AI output must be JSON text or an object, got {type(payload).__name__}")
    text = payload.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise NewsError(f"AI output is not valid JSON: {exc}") from exc


def _ideas_list(parsed) -> list:
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict):
        if "ideas" in parsed:
            ideas = parsed["ideas"]
            if not isinstance(ideas, list):
                raise NewsError("AI output field ideas must be a list")
            return ideas
        raise NewsError("AI output must be a list or an object with an ideas list")
    raise NewsError("AI output must be a list or an object with an ideas list")


def _match_headline(item: dict, headlines: list[dict]):
    by_id = {row["id"]: row for row in headlines}
    raw_id = item.get("headline_id", item.get("id"))
    matched = None
    if raw_id is not None and str(raw_id).strip() != "":
        try:
            hid = int(raw_id)
        except (TypeError, ValueError):
            return None, "headline_id is not an integer"
        matched = by_id.get(hid)
        if matched is None:
            return None, f"headline_id {hid} is not in the fetched headlines"
    headline = item.get("headline", item.get("HEADLINE", item.get("source_headline")))
    link = item.get("link", item.get("LINK"))
    if matched is None:
        if not isinstance(headline, str) or not headline.strip():
            return None, "headline is missing"
        if not isinstance(link, str) or not link.strip():
            return None, "link is missing"
        want_title = _normalize_headline(headline)
        want_link = link.strip()
        hits = [
            row
            for row in headlines
            if _normalize_headline(row["headline"]) == want_title and row["link"].strip() == want_link
        ]
        if not hits:
            return None, "headline and link do not match a fetched headline"
        if len(hits) > 1:
            return None, "headline and link match more than one fetched item"
        matched = hits[0]
    else:
        if isinstance(headline, str) and headline.strip():
            if _normalize_headline(headline) != _normalize_headline(matched["headline"]):
                return None, "headline does not match the fetched headline for that id"
        if isinstance(link, str) and link.strip() and link.strip() != matched["link"].strip():
            return None, "link does not match the fetched link for that id"
    return matched, None


def validate_scores(payload, headlines: list[dict]) -> dict:
    """Keep only items that match the schema and a fetched headline.

    Malformed items are dropped and named. Nothing is guessed.
    """
    parsed = _extract_json(payload)
    raw_ideas = _ideas_list(parsed)
    kept = []
    dropped = []
    for index, item in enumerate(raw_ideas, start=1):
        label = f"item {index}"
        if not isinstance(item, dict):
            dropped.append(f"{label}: not an object")
            continue
        ticker_raw = item.get("ticker", item.get("TICKER", item.get("asset")))
        trend_raw = item.get("trend", item.get("TREND"))
        reason_raw = item.get("reason", item.get("REASON"))
        try:
            ticker = normalize_symbol(ticker_raw if isinstance(ticker_raw, str) else "")
        except QuoteError:
            dropped.append(f"{label}: ticker {ticker_raw!r} is not a valid symbol")
            continue
        if not isinstance(trend_raw, str) or trend_raw.strip().upper() not in {"UP", "DOWN"}:
            dropped.append(f"{label}: trend {trend_raw!r} is not UP or DOWN")
            continue
        trend = trend_raw.strip().upper()
        if not isinstance(reason_raw, str) or not _one_line(reason_raw):
            dropped.append(f"{label}: reason is missing")
            continue
        reason = _one_line(reason_raw)
        if "\n" in str(reason_raw).strip() or "\r" in str(reason_raw):
            dropped.append(f"{label}: reason must be one line")
            continue
        matched, match_error = _match_headline(item, headlines)
        if match_error:
            dropped.append(f"{label}: {match_error}")
            continue
        kept.append(
            {
                "ticker": ticker,
                "trend": trend,
                "reason": reason,
                "headline": matched["headline"],
                "link": matched["link"],
                "published": matched["published"],
                "published_et": matched["published_et"],
                "age": matched["age"],
                "feed": matched["feed"],
                "headline_id": matched["id"],
            }
        )
    return {"ideas": kept, "dropped": dropped}


def resolve_llm_settings(environ: dict | None) -> dict | None:
    """Return provider settings, or None when no key is set. Never returns the key in logs."""
    env = environ if environ is not None else {}
    chosen_name = None
    chosen_key = None
    for name in KEY_ENV_ORDER:
        raw = env.get(name)
        if raw is not None and str(raw).strip() != "":
            chosen_name = name
            chosen_key = str(raw).strip()
            break
    if chosen_key is None:
        return None
    base = env.get("LLM_API_BASE")
    model = env.get("LLM_MODEL")
    if chosen_name in {"XAI_API_KEY", "GROK_API_KEY"}:
        default_base = XAI_BASE
        default_model = DEFAULT_XAI_MODEL
    else:
        default_base = OPENAI_BASE
        default_model = DEFAULT_OPENAI_MODEL
    base_url = str(base).strip() if base is not None and str(base).strip() else default_base
    model_name = str(model).strip() if model is not None and str(model).strip() else default_model
    return {
        "key_name": chosen_name,
        "key": chosen_key,
        "base": base_url.rstrip("/"),
        "model": model_name,
    }


def build_score_prompt(headlines: list[dict]) -> str:
    lines = [
        "You score news headlines for a human paper-trading journal.",
        "Return ONLY JSON with this shape:",
        '{"ideas":[{"headline_id":1,"ticker":"AAPL","trend":"UP","reason":"one line",'
        '"headline":"exact headline text","link":"exact link"}]}',
        "Rules:",
        "- ticker is a US equity symbol, not a company name.",
        "- trend is UP or DOWN.",
        "- reason is one line.",
        "- headline and link must copy a fetched item exactly.",
        "- headline_id is the number shown below.",
        "- Skip headlines that do not name a liquid US company.",
        "- Do not invent headlines, links, times, or prices.",
        "- These are suggestions only. Do not give orders.",
        "",
        "Headlines:",
    ]
    for row in headlines:
        published = row["published_et"] or "published time missing"
        lines.append(
            f"{row['id']}. [{row['feed']}] {row['headline']} | {row['link']} | {published} | age {row['age']}"
        )
    return "\n".join(lines)


def call_llm(settings: dict, prompt: str, opener=None) -> str:
    """POST an OpenAI-compatible chat completion. The key is not printed."""
    url = settings["base"] + "/chat/completions"
    body = json.dumps(
        {
            "model": settings["model"],
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": "Return only JSON. No markdown. Ideas only. No orders.",
                },
                {"role": "user", "content": prompt},
            ],
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + settings["key"],
            "User-Agent": USER_AGENT,
        },
    )
    fetch = urllib.request.urlopen if opener is None else opener
    try:
        with fetch(request, timeout=60) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raise NewsError(f"LLM HTTP {exc.code} from {settings['key_name']}") from exc
    except urllib.error.URLError as exc:
        raise NewsError(f"LLM request failed: {exc.reason}") from exc
    except TimeoutError as exc:
        raise NewsError("LLM request timed out") from exc
    except OSError as exc:
        raise NewsError(f"LLM request failed: {exc}") from exc
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise NewsError("LLM response was not JSON") from exc
    try:
        content = parsed["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise NewsError("LLM response had no message content") from exc
    if not isinstance(content, str) or not content.strip():
        raise NewsError("LLM response content was empty")
    return content


def _as_price(value):
    if value is None or value == "":
        return None
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or price <= 0:
        return None
    return round(price, 2)


def _parse_bar_time(value):
    if value is None:
        return None
    to_pydatetime = getattr(value, "to_pydatetime", None)
    if callable(to_pydatetime):
        try:
            value = to_pydatetime()
        except Exception:
            return None
    if isinstance(value, datetime):
        return _as_eastern(value)
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _as_eastern(parsed)


def _hour_bars(frame, symbol: str):
    if frame is None:
        return []
    if isinstance(frame, list | tuple):
        bars = []
        for item in frame:
            if isinstance(item, dict):
                stamp = item.get("time", item.get("date"))
                raw = item.get("close", item.get("Close"))
            else:
                stamp, raw = item
            bars.append((stamp, raw))
        return bars
    columns = getattr(frame, "columns", None)
    if columns is None or "Close" not in list(columns):
        raise QuoteError(f"No hour bars for {symbol}: history has no Close column")
    series = frame["Close"]
    index = getattr(series, "index", None)
    if index is not None and hasattr(series, "tolist"):
        return list(zip(list(index), series.tolist()))
    return list(series.items())


def fetch_hour_change(symbol: str, ticker_factory=None, now=None) -> dict:
    """Return the last-hour percent change from Yahoo hourly closes.

    Uses delayed/historical 1h bars, not a last-price shortcut. A missing
    pair of bars is a QuoteError. No price is invented.
    """
    cleaned = normalize_symbol(symbol)
    moment = _as_eastern(now) if now is not None else datetime.now(EASTERN)
    if ticker_factory is None:
        import yfinance as yf

        factory = yf.Ticker
    else:
        factory = ticker_factory
    try:
        ticker = factory(cleaned)
    except QuoteError:
        raise
    except Exception as exc:
        raise QuoteError(f"Failed to fetch {cleaned}: {exc}") from exc
    history = getattr(ticker, "history", None)
    if not callable(history):
        raise QuoteError(f"No hour bars for {cleaned}: ticker has no history")
    try:
        try:
            frame = history(period="5d", interval="1h", auto_adjust=False, actions=False)
        except TypeError:
            frame = history()
    except QuoteError:
        raise
    except Exception as exc:
        raise QuoteError(f"No hour bars for {cleaned}: {exc}") from exc
    usable = []
    for stamp, raw in _hour_bars(frame, cleaned):
        bar_time = _parse_bar_time(stamp)
        price = _as_price(raw)
        if bar_time is None or price is None:
            continue
        if bar_time > moment:
            continue
        usable.append((bar_time, price))
    usable.sort(key=lambda item: item[0])
    if len(usable) < 2:
        raise QuoteError(f"No hour change for {cleaned}: fewer than two hourly closes")
    prev_time, prev_price = usable[-2]
    last_time, last_price = usable[-1]
    change_pct = round((last_price - prev_price) / prev_price * 100, 2)
    return {
        "symbol": cleaned,
        "change_pct": change_pct,
        "prev": prev_price,
        "last": last_price,
        "prev_time": prev_time,
        "time": last_time,
        "source": HOUR_SOURCE,
    }


def _close_confirm(symbol: str, trend: str, closer, now) -> dict:
    quote = closer(symbol)
    if not isinstance(quote, dict):
        raise QuoteError(f"No closing quote for {symbol}")
    close = _as_price(quote.get("close"))
    source = quote.get("source")
    stamp = quote.get("time")
    if close is None or not isinstance(source, str) or not source.strip() or stamp is None:
        raise QuoteError(f"No closing quote for {symbol}: close, source, or time missing")
    shown_time = format_et(stamp) if isinstance(stamp, datetime) else str(stamp).strip()
    return {
        "ok": False,
        "price": close,
        "source": source.strip(),
        "time": shown_time,
        "text": (
            f"hour check unavailable; last completed close {close:.2f} at {shown_time} "
            f"source: {source.strip()}. Close is not a last-hour move, so the "
            f"{HOUR_MOVE_PCT:g}% hour check was not applied."
        ),
    }


def confirm_price(symbol: str, trend: str, hour_fetcher, closer, now) -> dict:
    """Price-confirmation cell. Never invents a price."""
    try:
        move = hour_fetcher(symbol)
        change = float(move["change_pct"])
        last = _as_price(move.get("last"))
        source = str(move.get("source") or "").strip()
        stamp = move.get("time")
        if last is None or not source or stamp is None:
            raise QuoteError(f"No hour change for {symbol}: price, source, or time missing")
        shown_time = format_et(stamp) if isinstance(stamp, datetime) else str(stamp).strip()
        signed = f"{change:+.2f}%"
        if trend == "UP":
            confirmed = change >= HOUR_MOVE_PCT
            need = f"up at least {HOUR_MOVE_PCT:g}%"
        else:
            confirmed = change <= -HOUR_MOVE_PCT
            need = f"down at least {HOUR_MOVE_PCT:g}%"
        verdict = "confirmed" if confirmed else "not confirmed"
        text = (
            f"{verdict}: last hour {signed} (need {need}); "
            f"hourly close {last:.2f} at {shown_time} source: {source}"
        )
        return {
            "ok": True,
            "price": last,
            "source": source,
            "time": shown_time,
            "text": text,
        }
    except (QuoteError, KeyError, TypeError, ValueError) as hour_exc:
        try:
            fallback = _close_confirm(symbol, trend, closer, now)
            fallback["text"] = (
                f"hour check failed: {hour_exc}. " + fallback["text"]
            )
            return fallback
        except (QuoteError, KeyError, TypeError, ValueError) as close_exc:
            return {
                "ok": False,
                "price": None,
                "source": "",
                "time": "",
                "text": (
                    f"price check failed: {hour_exc}; close also failed: {close_exc}. "
                    "No price invented."
                ),
            }


def idea_row(idea: dict, scored_at: datetime, price: dict) -> dict:
    price_value = "" if price.get("price") is None else f"{price['price']:.2f}"
    return {
        "DATE_ET": format_et(scored_at),
        "TICKER": idea["ticker"],
        "TREND": idea["trend"],
        "REASON": idea["reason"],
        "HEADLINE": idea["headline"],
        "LINK": idea["link"],
        "PUBLISHED_ET": idea["published_et"] or "published time missing",
        "AGE": idea["age"],
        "PRICE_CHECK": price["text"],
        "PRICE": price_value,
        "PRICE_SOURCE": price.get("source") or "",
        "PRICE_TIME": price.get("time") or "",
        "NOTE": SUGGESTION_NOTE,
    }


def load_ideas_csv(path: str) -> dict:
    if not os.path.exists(path):
        return {"state": "missing", "rows": []}
    if os.path.isdir(path):
        raise NewsError(f"ideas path is a directory: {path}")
    try:
        with open(path, newline="", encoding="utf-8-sig") as handle:
            content = handle.read()
    except OSError as exc:
        raise NewsError(f"could not read ideas file: {exc}") from exc
    if content.strip() == "":
        raise NewsError(f"ideas file is empty and has no header: {path}")
    reader = csv.reader(io.StringIO(content))
    try:
        fieldnames = next(reader)
    except StopIteration as exc:
        raise NewsError(f"ideas file is empty and has no header: {path}") from exc
    cleaned = [name.strip() for name in fieldnames]
    if cleaned != list(IDEA_COLUMNS):
        raise NewsError(
            "ideas file header does not match the news-ideas columns. File not changed."
        )
    rows = []
    for line_number, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        if len(cells) != len(cleaned):
            raise NewsError(
                f"ideas row {line_number} has {len(cells)} columns, header has {len(cleaned)}"
            )
        rows.append(dict(zip(cleaned, cells)))
    return {"state": "ok", "rows": rows}


def write_ideas_csv(path: str, rows: list[dict]) -> None:
    """Append dated idea rows. Creates the file when it is missing."""
    if is_trade_journal_path(path):
        raise NewsError("refusing to write trade-journal.csv. Ideas go to a separate file.")
    directory = os.path.dirname(os.path.abspath(path)) or "."
    if not os.path.isdir(directory):
        raise NewsError(f"ideas directory does not exist: {directory}")
    existing = load_ideas_csv(path)
    combined = list(existing["rows"]) + list(rows)
    fd, tmp = tempfile.mkstemp(prefix=".news-ideas-", suffix=".csv", dir=directory)
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=list(IDEA_COLUMNS),
                lineterminator="\n",
                extrasaction="ignore",
            )
            writer.writeheader()
            for row in combined:
                writer.writerow({name: row.get(name, "") for name in IDEA_COLUMNS})
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def export_headlines(path: str, headlines: list[dict], scored_at: datetime) -> None:
    payload = {
        "exported_at_et": format_et(scored_at),
        "note": "Unscored headlines. Score them elsewhere, then import with --scores-json.",
        "headlines": [
            {
                "id": row["id"],
                "feed": row["feed"],
                "headline": row["headline"],
                "link": row["link"],
                "published_et": row["published_et"],
                "age": row["age"],
            }
            for row in headlines
        ],
    }
    directory = os.path.dirname(os.path.abspath(path)) or "."
    if directory and not os.path.isdir(directory):
        raise NewsError(f"export directory does not exist: {directory}")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


def load_scores_json(path: str):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as exc:
        raise NewsError(f"could not read scores JSON: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise NewsError(f"scores JSON is not valid JSON: {exc}") from exc


def render_report(report: dict) -> str:
    lines = [
        "=" * 60,
        "         NEWS HEADLINE IDEAS",
        "=" * 60,
        "Ideas only. No broker. No orders.",
        AI_WARNING,
        DELAY_NOTE,
        "A paper entry still needs the 1% risk check, ENTRY/STOP/TARGET/SIZE/RISK %,",
        "and the owner's yes. This command does not write trade-journal.csv.",
        f"Scored at: {format_et(report['scored_at'])}",
        f"Ideas file: {report['ideas_path']}",
    ]
    lines.append(
        f"Feeds: {report['feeds_ok']} of {report['feeds_tried']} returned headlines."
    )
    if report["feed_failures"]:
        lines.append("Feed failures:")
        lines.extend(f"  {item}" for item in report["feed_failures"])
    else:
        lines.append("Feed failures: none")
    lines.append("")
    lines.append("Headlines")
    if not report["headlines"]:
        lines.append("No headlines were fetched. Nothing was invented.")
    for row in report["headlines"]:
        published = row["published_et"] or "published time missing"
        link = row["link"] or "link missing"
        lines.append(
            f"{row['id']}. [{row['feed']}] {row['headline']}"
        )
        lines.append(f"    {link}")
        lines.append(f"    published {published} | age {row['age']}")
    lines.append("")
    if report["score_mode"] == "unscored":
        lines.append(report["score_message"])
        lines.append("Headlines are listed unscored. No scores were invented.")
    elif report["score_mode"] == "failed":
        lines.append(report["score_message"])
        lines.append("No scores were invented.")
    else:
        lines.append(f"Score source: {report['score_message']}")
        if report["dropped"]:
            lines.append("Dropped malformed scores:")
            lines.extend(f"  {item}" for item in report["dropped"])
        else:
            lines.append("Dropped malformed scores: none")
        lines.append("")
        lines.append("Ideas")
        if not report["ideas"]:
            lines.append("No valid ideas. Nothing was invented.")
        for idea in report["ideas"]:
            lines.append(
                f"{idea['ticker']} {idea['trend']}: {idea['reason']}"
            )
            lines.append(f"    headline: {idea['headline']}")
            lines.append(f"    link: {idea['link']}")
            lines.append(
                f"    published {idea['published_et'] or 'published time missing'} | age {idea['age']}"
            )
            lines.append(f"    price check: {idea['price']['text']}")
            lines.append(f"    {SUGGESTION_NOTE}")
    if report.get("export_path"):
        lines.append("")
        lines.append(f"Wrote unscored headlines JSON: {report['export_path']}")
    lines.append("")
    if report.get("write_message"):
        lines.append(report["write_message"])
    lines.append("=" * 60)
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Score public RSS headlines into ideas only. Does not place orders.",
        exit_on_error=False,
    )
    parser.add_argument("ideas", nargs="?", default=None, help="Ideas CSV path. Overrides NEWS_IDEAS.")
    parser.add_argument("--ideas", dest="ideas_opt", default=None, help="Ideas CSV path. Overrides NEWS_IDEAS.")
    parser.add_argument("--dry-run", action="store_true", help="Print the report and do not write the ideas CSV.")
    parser.add_argument("--write", action="store_true", help="Write dated idea rows. This is the default when scores exist.")
    parser.add_argument("--export-headlines", default=None, help="Write fetched headlines as JSON for scoring elsewhere.")
    parser.add_argument("--scores-json", default=None, help="Import AI scores from a JSON file and validate them.")
    parser.add_argument("--skip-price-check", action="store_true", help="Skip the Yahoo price-confirmation column.")
    return parser


def run(
    ideas_path: str,
    *,
    dry_run: bool,
    export_path: str | None,
    scores_path: str | None,
    skip_price_check: bool,
    environ: dict | None,
    feed_fetcher=None,
    llm_caller=None,
    hour_fetcher=None,
    closer=None,
    now=None,
    feeds=None,
) -> dict:
    if is_trade_journal_path(ideas_path):
        raise NewsError("refusing to use trade-journal.csv. Pass a news-ideas path.")
    fetched = fetch_headlines(feeds=feeds, fetcher=feed_fetcher, now=now)
    headlines = fetched["headlines"]
    scored_at = fetched["scored_at"]
    report = {
        "scored_at": scored_at,
        "ideas_path": ideas_path,
        "feeds_ok": fetched["feeds_ok"],
        "feeds_tried": fetched["feeds_tried"],
        "feed_failures": fetched["failures"],
        "headlines": headlines,
        "ideas": [],
        "dropped": [],
        "score_mode": "unscored",
        "score_message": "",
        "export_path": None,
        "write_message": "",
        "rows": [],
    }
    if export_path:
        export_headlines(export_path, headlines, scored_at)
        report["export_path"] = export_path

    payload = None
    if scores_path:
        payload = load_scores_json(scores_path)
        report["score_mode"] = "imported"
        report["score_message"] = f"imported JSON {scores_path}"
    else:
        settings = resolve_llm_settings(environ)
        if settings is None:
            report["score_mode"] = "unscored"
            report["score_message"] = (
                "No AI key set. Set LLM_API_KEY, OPENAI_API_KEY, XAI_API_KEY, or "
                "GROK_API_KEY to score, or pass --scores-json with scores produced elsewhere. "
                "Optional: LLM_API_BASE and LLM_MODEL."
            )
        elif not headlines:
            report["score_mode"] = "failed"
            report["score_message"] = "No headlines to score."
        else:
            prompt = build_score_prompt(headlines)
            caller = call_llm if llm_caller is None else llm_caller
            try:
                payload = caller(settings, prompt)
                report["score_mode"] = "llm"
                report["score_message"] = (
                    f"LLM via {settings['key_name']} model {settings['model']}"
                )
            except NewsError as exc:
                report["score_mode"] = "failed"
                report["score_message"] = str(exc)

    if payload is not None:
        checked = validate_scores(payload, headlines)
        report["dropped"] = checked["dropped"]
        hour = fetch_hour_change if hour_fetcher is None else hour_fetcher
        close = fetch_closing_quote if closer is None else closer
        ideas = []
        rows = []
        for item in checked["ideas"]:
            if skip_price_check:
                price = {
                    "ok": False,
                    "price": None,
                    "source": "",
                    "time": "",
                    "text": "price check skipped. No price invented.",
                }
            else:
                price = confirm_price(item["ticker"], item["trend"], hour, close, scored_at)
            idea = dict(item)
            idea["price"] = price
            ideas.append(idea)
            rows.append(idea_row(idea, scored_at, price))
        report["ideas"] = ideas
        report["rows"] = rows

    if dry_run:
        report["write_message"] = "Dry run. Ideas file not written."
        return report
    if report["score_mode"] in {"unscored", "failed"}:
        report["write_message"] = "No scored ideas. Ideas file not written."
        return report
    if not report["rows"]:
        report["write_message"] = "No valid ideas. Ideas file not written."
        return report
    write_ideas_csv(ideas_path, report["rows"])
    report["write_message"] = (
        f"Wrote {len(report['rows'])} idea row(s) to {ideas_path}. "
        "trade-journal.csv was not changed."
    )
    return report


def main(
    argv=(),
    environ: dict | None = None,
    feed_fetcher=None,
    llm_caller=None,
    hour_fetcher=None,
    closer=None,
    now=None,
    feeds=None,
) -> int:
    use_env = environ if environ is not None else (os.environ if argv is None else None)
    try:
        args = _parser().parse_args(None if argv is None else list(argv))
    except (argparse.ArgumentError, SystemExit) as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.write and args.dry_run:
        print("pass either --write or --dry-run", file=sys.stderr)
        return 2
    if args.ideas and args.ideas_opt and os.path.abspath(args.ideas) != os.path.abspath(args.ideas_opt):
        print("pass the ideas path once", file=sys.stderr)
        return 2
    dry_run = bool(args.dry_run)
    path = resolve_ideas_path(args.ideas_opt or args.ideas, use_env)
    try:
        report = run(
            path,
            dry_run=dry_run,
            export_path=args.export_headlines,
            scores_path=args.scores_json,
            skip_price_check=args.skip_price_check,
            environ=use_env if use_env is not None else {},
            feed_fetcher=feed_fetcher,
            llm_caller=llm_caller,
            hour_fetcher=hour_fetcher,
            closer=closer,
            now=now,
            feeds=feeds,
        )
    except NewsError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(render_report(report))
    if report["score_mode"] == "failed":
        return 1
    if report["feeds_ok"] == 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(argv=None))
