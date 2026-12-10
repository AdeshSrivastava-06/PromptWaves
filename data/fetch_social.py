"""Fetch public Reddit RSS sentiment items (optional, skips if unavailable)."""

from __future__ import annotations

import logging
from datetime import UTC
from email.utils import parsedate_to_datetime

import feedparser

from core.config import UNIVERSE
from core.db import get_conn, update_source_status, upsert_document, utc_now_iso
from data.http_client import extract_html_text, make_session, polite_get

logger = logging.getLogger(__name__)

SUBREDDITS = [
    ("Reddit r/IndianStreetBets", "https://www.reddit.com/r/IndianStreetBets/.rss"),
    ("Reddit r/IndiaInvestments", "https://www.reddit.com/r/IndiaInvestments/.rss"),
]


def _match_tickers(text: str) -> list[str]:
    low = text.lower()
    matched = []
    for ticker, meta in UNIVERSE.items():
        for alias in meta["aliases"]:
            if alias.lower() in low:
                matched.append(ticker)
                break
    return matched


def fetch_all_social() -> dict[str, int]:
    session = make_session()
    fetched_at = utc_now_iso()
    counts: dict[str, int] = {}
    errors: list[str] = []
    total = 0

    for name, url in SUBREDDITS:
        added = 0
        try:
            resp = polite_get(session, url, check_robots=False, timeout=10)
            if resp is None:
                counts[name] = 0
                errors.append(f"{name}: unavailable or rate-limited")
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:20]:
                title = str(entry.get("title") or "").strip()
                raw_summary = str(entry.get("summary") or entry.get("content", [{}])[0].get("value", "") or "")
                summary = extract_html_text(raw_summary, max_chars=1500) or raw_summary[:1500]
                link = str(entry.get("link") or url).strip()
                pub_raw = entry.get("published") or entry.get("updated") or ""
                try:
                    dt = parsedate_to_datetime(pub_raw)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=UTC)
                    pub_at = dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                except (ValueError, TypeError):
                    pub_at = utc_now_iso()

                text = f"{title}\n\n{summary}".strip()
                if len(text) < 20:
                    continue
                matched = _match_tickers(text)
                targets = matched or ["MARKET"]
                with get_conn() as conn:
                    for t in targets:
                        _, is_new = upsert_document(
                            conn,
                            ticker=t,
                            source=name,
                            source_type="social",
                            url=link,
                            title=title,
                            published_at=pub_at,
                            fetched_at=fetched_at,
                            text=text,
                            trust_score=0.25,
                            safety_status="pending",
                        )
                        if is_new:
                            added += 1
            counts[name] = added
            total += added
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            counts[name] = 0
            errors.append(f"{name}: {exc}")

    with get_conn() as conn:
        update_source_status(
            conn,
            "social_reddit_rss",
            status="ok" if total > 0 else "skipped",
            doc_count=total,
            error_message="; ".join(errors[:3]),
        )
    return counts
