"""Fetch financial news from Indian business RSS feeds and Google News RSS."""

from __future__ import annotations

import logging
from datetime import UTC
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

import feedparser

from core.config import TICKERS, UNIVERSE
from core.db import get_conn, update_source_status, upsert_document, utc_now_iso
from data.http_client import extract_html_text, make_session, polite_get

logger = logging.getLogger(__name__)

RSS_FEEDS: list[tuple[str, str, float]] = [
    ("Economic Times", "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms", 0.78),
    ("Moneycontrol", "https://www.moneycontrol.com/rss/latestnews.xml", 0.75),
    ("Moneycontrol Markets", "https://www.moneycontrol.com/rss/marketreports.xml", 0.75),
    ("Business Standard", "https://www.business-standard.com/rss/markets-106.rss", 0.78),
    ("Mint", "https://www.livemint.com/rss/markets", 0.78),
]


def _parse_rss_date(entry: dict) -> str:
    for key in ("published", "updated"):
        raw = entry.get(key)
        if raw:
            try:
                dt = parsedate_to_datetime(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            except (ValueError, TypeError):
                logger.debug("Failed parsing news RSS date", exc_info=True)
    return utc_now_iso()


def _match_tickers(text: str) -> list[str]:
    low = text.lower()
    matched = []
    for ticker, meta in UNIVERSE.items():
        for alias in meta["aliases"]:
            if alias.lower() in low:
                matched.append(ticker)
                break
    return matched


def _fetch_article_body(session, url: str) -> str:
    if "news.google.com" in url:
        return ""
    resp = polite_get(session, url, check_robots=True, timeout=8)
    if resp is None:
        return ""
    return extract_html_text(resp.text, max_chars=4000)


def fetch_news_for_ticker(ticker: str, max_items: int = 8) -> int:
    """Fetch company-specific Google News RSS items for a single ticker."""
    session = make_session()
    fetched_at = utc_now_iso()
    name = UNIVERSE[ticker]["name"]
    query = quote_plus(f'"{name}" OR {UNIVERSE[ticker]["nse_symbol"]} stock')
    url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
    resp = polite_get(session, url, check_robots=False, timeout=12)
    if resp is None:
        return 0

    feed = feedparser.parse(resp.text)
    inserted = 0
    for entry in feed.entries[:max_items]:
        title = str(entry.get("title") or "").strip()
        summary = str(entry.get("summary") or entry.get("description") or "").strip()
        link = str(entry.get("link") or url).strip()
        pub_at = _parse_rss_date(entry)
        src = "Google News"
        if isinstance(entry.get("source"), dict) and entry["source"].get("title"):
            src = f"Google News ({entry['source']['title']})"
        text = f"{title}\n\n{summary}".strip()
        if len(text) < 20:
            continue
        with get_conn() as conn:
            _, is_new = upsert_document(
                conn,
                ticker=ticker,
                source=src,
                source_type="news",
                url=link,
                title=title,
                published_at=pub_at,
                fetched_at=fetched_at,
                text=text,
                trust_score=0.68,
                safety_status="pending",
            )
            if is_new:
                inserted += 1
    return inserted


def fetch_all_news() -> dict[str, int]:
    """Fetch all financial RSS feeds and per-company Google News RSS."""
    session = make_session()
    fetched_at = utc_now_iso()
    counts: dict[str, int] = {}
    errors: list[str] = []
    total_rss = 0

    for feed_name, feed_url, trust in RSS_FEEDS:
        feed_count = 0
        try:
            resp = polite_get(session, feed_url, check_robots=False, timeout=12)
            if resp is None:
                errors.append(f"{feed_name}: HTTP failed")
                counts[feed_name] = 0
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:25]:
                title = str(entry.get("title") or "").strip()
                summary = str(entry.get("summary") or entry.get("description") or "").strip()
                link = str(entry.get("link") or feed_url).strip()
                pub_at = _parse_rss_date(entry)
                matched = _match_tickers(f"{title} {summary}")
                target_tickers = matched or ["MARKET"]
                body = _fetch_article_body(session, link) if matched else ""
                full_text = f"{title}\n\n{summary}\n\n{body}".strip()
                if len(full_text) < 20:
                    continue
                with get_conn() as conn:
                    for t in target_tickers:
                        _, is_new = upsert_document(
                            conn,
                            ticker=t,
                            source=feed_name,
                            source_type="news",
                            url=link,
                            title=title,
                            published_at=pub_at,
                            fetched_at=fetched_at,
                            text=full_text,
                            trust_score=trust,
                            safety_status="pending",
                        )
                        if is_new:
                            feed_count += 1
            counts[feed_name] = feed_count
            total_rss += feed_count
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            counts[feed_name] = 0
            errors.append(f"{feed_name}: {exc}")

    gnews_total = 0
    for ticker in TICKERS:
        try:
            n = fetch_news_for_ticker(ticker, max_items=6)
            counts[f"GNews:{ticker}"] = n
            gnews_total += n
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            counts[f"GNews:{ticker}"] = 0
            errors.append(f"GNews {ticker}: {exc}")

    with get_conn() as conn:
        update_source_status(
            conn,
            "financial_news_rss",
            status="ok" if (total_rss + gnews_total) > 0 else "error",
            doc_count=total_rss + gnews_total,
            error_message="; ".join(errors[:4]),
        )
    return counts
