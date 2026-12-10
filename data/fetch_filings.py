"""Fetch corporate filings, results, and transcripts from NSE, BSE, or company IR."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import quote_plus, urljoin

import requests
from bs4 import BeautifulSoup

from core.config import TICKERS, UNIVERSE, USER_AGENT
from core.db import get_conn, update_source_status, upsert_document, utc_now_iso
from data.http_client import (
    extract_html_text,
    extract_pdf_text,
    make_session,
    polite_get,
)

logger = logging.getLogger(__name__)


def _parse_date_iso(raw: str) -> str:
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            dt = datetime.strptime(raw.strip()[:19], fmt)
            return dt.replace(tzinfo=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        except ValueError:
            logger.debug("Skipping non-matching date format for %r", raw)
    return utc_now_iso()


def _fetch_nse_announcements(session, ticker: str, nse_symbol: str, max_items: int = 5) -> list[dict]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-announcements",
    }
    try:
        session.get("https://www.nseindia.com", headers=headers, timeout=10)
        url = (
            "https://www.nseindia.com/api/corporate-announcements"
            f"?index=equities&symbol={quote_plus(nse_symbol)}"
        )
        resp = session.get(url, headers=headers, timeout=12)
        if resp.status_code != 200:
            return []
        data = resp.json()
        if not isinstance(data, list):
            return []
        items = []
        for row in data[:max_items]:
            desc = str(row.get("desc") or "").strip()
            attch = str(row.get("attchmntFile") or "").strip()
            dt_str = str(row.get("an_dt") or row.get("dt") or "")
            items.append(
                {
                    "source": "NSE Corporate Announcements",
                    "title": desc or f"{nse_symbol} Filing",
                    "url": attch or url,
                    "pdf_url": attch if attch.lower().endswith(".pdf") else "",
                    "published_at": _parse_date_iso(dt_str),
                    "summary": f"{desc}. {row.get('attchmntText', '')}".strip(),
                }
            )
        return items
    except (requests.RequestException, ValueError, KeyError):
        return []
    return items


def _fetch_bse_announcements(session, ticker: str, bse_code: str, max_items: int = 5) -> list[dict]:
    today = datetime.now(UTC)
    prev = today - timedelta(days=90)
    url = (
        "https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w"
        f"?pageno=1&strCat=-1&strPrevDate={prev.strftime('%Y%m%d')}"
        f"&strScrip={bse_code}&strSearch=P&strToDate={today.strftime('%Y%m%d')}&strType=C"
    )
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Referer": "https://www.bseindia.com/",
        "Origin": "https://www.bseindia.com",
    }
    try:
        resp = session.get(url, headers=headers, timeout=12)
        if resp.status_code != 200:
            return []
        payload = resp.json()
        rows = payload.get("Table", []) if isinstance(payload, dict) else []
        items = []
        for row in rows[:max_items]:
            headline = str(row.get("HEADLINE") or row.get("NEWSSUB") or "").strip()
            attach = str(row.get("ATTACHMENTNAME") or "").strip()
            pdf_url = (
                f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{attach}"
                if attach.lower().endswith(".pdf")
                else ""
            )
            dt_str = str(row.get("NEWS_DT") or row.get("DT_TM") or "")
            items.append(
                {
                    "source": "BSE Corporate Announcements",
                    "title": headline or f"{ticker} BSE Filing",
                    "url": pdf_url or "https://www.bseindia.com/",
                    "pdf_url": pdf_url,
                    "published_at": _parse_date_iso(dt_str),
                    "summary": headline,
                }
            )
        return items
    except (requests.RequestException, ValueError, KeyError):
        return []
    return items


def _fetch_ir_fallback(session, ticker: str, ir_url: str) -> list[dict]:
    resp = polite_get(session, ir_url, check_robots=True)
    if resp is None:
        return []
    text = extract_html_text(resp.text, max_chars=5000)
    pdf_url = ""
    try:
        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = str(a["href"])
            if ".pdf" in href.lower():
                pdf_url = urljoin(ir_url, href)
                break
    except (OSError, ValueError, RuntimeError) as exc:
        logger.debug("Failed parsing IR HTML links for %s: %s", ticker, exc)
    if not text and not pdf_url:
        return []
    return [
        {
            "source": "Company Investor Relations",
            "title": f"{UNIVERSE[ticker]['name']} Investor Relations",
            "url": ir_url,
            "pdf_url": pdf_url,
            "published_at": utc_now_iso(),
            "summary": text[:2000],
        }
    ]


def fetch_filings_for_ticker(ticker: str) -> tuple[int, str]:
    """Fetch filings for one ticker via NSE -> BSE -> Company IR. Returns (count, source_used)."""
    meta = UNIVERSE[ticker]
    session = make_session()
    fetched_at = utc_now_iso()

    items = _fetch_nse_announcements(session, ticker, meta["nse_symbol"], max_items=3)
    source_used = "NSE"
    if not items:
        items = _fetch_bse_announcements(session, ticker, meta["bse_code"], max_items=3)
        source_used = "BSE"
    if not items:
        items = _fetch_ir_fallback(session, ticker, meta["ir_url"])
        source_used = "IR"
    if not items:
        return 0, "none"

    inserted = 0
    pdfs_downloaded = 0
    for item in items:
        body = item["summary"]
        if item["pdf_url"] and pdfs_downloaded < 1:
            pdf_resp = polite_get(
                session,
                item["pdf_url"],
                headers={"User-Agent": USER_AGENT, "Referer": item["url"]},
                check_robots=False,
            )
            if pdf_resp is not None and len(pdf_resp.content) > 500:
                pdf_text = extract_pdf_text(pdf_resp.content)
                if pdf_text:
                    body = f"{item['title']}\n\n{pdf_text}"
                    pdfs_downloaded += 1

        if not body or len(body) < 30:
            continue

        with get_conn() as conn:
            _, is_new = upsert_document(
                conn,
                ticker=ticker,
                source=item["source"],
                source_type="filing",
                url=item["url"],
                title=item["title"],
                published_at=item["published_at"],
                fetched_at=fetched_at,
                text=body,
                trust_score=0.95,
                safety_status="trusted",
                safety_reason="Official exchange or company investor relations filing",
            )
            if is_new:
                inserted += 1

    return inserted, source_used


def fetch_all_filings() -> dict[str, int]:
    counts: dict[str, int] = {}
    errors: list[str] = []
    total = 0
    for ticker in TICKERS:
        try:
            n, src = fetch_filings_for_ticker(ticker)
            counts[f"{ticker} ({src})"] = n
            total += n
            logger.info("filings %s: +%d (%s)", ticker, n, src)
        except (requests.RequestException, OSError, ValueError, RuntimeError) as exc:
            counts[ticker] = 0
            errors.append(f"{ticker}: {exc}")
            logger.warning("filings %s: ERR %s", ticker, exc)

    with get_conn() as conn:
        existing = conn.execute(
            "SELECT COUNT(*) AS c FROM documents WHERE source_type = 'filing'"
        ).fetchone()["c"]
        update_source_status(
            conn,
            "exchange_filings",
            status="ok" if existing > 0 else "warning",
            doc_count=existing,
            error_message="; ".join(errors[:3]),
        )
    return counts
