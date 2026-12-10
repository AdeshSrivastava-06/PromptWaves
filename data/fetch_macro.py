"""Fetch macro policy, RBI, SEBI, and inflation data."""

from __future__ import annotations

import logging
from datetime import UTC
from email.utils import parsedate_to_datetime

import feedparser

from core.db import get_conn, update_source_status, upsert_document, utc_now_iso
from data.http_client import extract_html_text, make_session, polite_get

logger = logging.getLogger(__name__)

MACRO_FEEDS: list[tuple[str, str, float]] = [
    ("RBI Press Releases", "https://www.rbi.org.in/pressreleases_rss.xml", 0.95),
    ("RBI Notifications", "https://www.rbi.org.in/notifications_rss.xml", 0.95),
    ("SEBI Updates", "https://www.sebi.gov.in/sebirss.xml", 0.95),
    (
        "Macro CPI & RBI News",
        "https://news.google.com/rss/search?q=%22RBI+monetary+policy%22+OR+%22India+CPI+inflation%22+OR+%22MoSPI%22&hl=en-IN&gl=IN&ceid=IN:en",
        0.72,
    ),
]


def _parse_date(entry: dict) -> str:
    for key in ("published", "updated"):
        raw = entry.get(key)
        if raw:
            try:
                dt = parsedate_to_datetime(raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            except (ValueError, TypeError):
                logger.debug("Failed parsing macro RSS date", exc_info=True)
    return utc_now_iso()


def fetch_all_macro() -> dict[str, int]:
    session = make_session()
    fetched_at = utc_now_iso()
    counts: dict[str, int] = {}
    errors: list[str] = []
    total = 0

    for name, url, trust in MACRO_FEEDS:
        n_added = 0
        try:
            resp = polite_get(session, url, check_robots=False, timeout=12)
            if resp is None:
                counts[name] = 0
                errors.append(f"{name}: HTTP failed")
                continue
            feed = feedparser.parse(resp.text)
            for entry in feed.entries[:12]:
                title = str(entry.get("title") or "").strip()
                summary = str(entry.get("summary") or entry.get("description") or "").strip()
                link = str(entry.get("link") or url).strip()
                pub_at = _parse_date(entry)
                body = ""
                if "rbi.org.in" in link or "sebi.gov.in" in link:
                    art_resp = polite_get(session, link, check_robots=False, timeout=10)
                    if art_resp is not None:
                        body = extract_html_text(art_resp.text, max_chars=3000)
                text = f"{title}\n\n{summary}\n\n{body}".strip()
                if len(text) < 20:
                    continue
                is_official = trust >= 0.90
                with get_conn() as conn:
                    _, is_new = upsert_document(
                        conn,
                        ticker="MACRO",
                        source=name,
                        source_type="macro",
                        url=link,
                        title=title,
                        published_at=pub_at,
                        fetched_at=fetched_at,
                        text=text,
                        trust_score=trust,
                        safety_status="trusted" if is_official else "pending",
                        safety_reason="Official RBI/SEBI release" if is_official else "",
                    )
                    if is_new:
                        n_added += 1
            counts[name] = n_added
            total += n_added
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            counts[name] = 0
            errors.append(f"{name}: {exc}")

    with get_conn() as conn:
        update_source_status(
            conn,
            "macro_rbi_sebi",
            status="ok" if total > 0 else "warning",
            doc_count=total,
            error_message="; ".join(errors[:4]),
        )
    return counts
