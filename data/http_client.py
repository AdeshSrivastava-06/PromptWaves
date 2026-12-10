"""Polite HTTP client and PDF text extraction helpers."""

from __future__ import annotations

import io
import logging
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import pdfplumber
import pypdf
import requests
from bs4 import BeautifulSoup

from core.config import REQUEST_DELAY_SEC, USER_AGENT

logger = logging.getLogger(__name__)

_ROBOTS_CACHE: dict[str, RobotFileParser | None] = {}
_LAST_REQUEST_TIME: dict[str, float] = {}


def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    return session


def _polite_wait(host: str) -> None:
    now = time.time()
    last = _LAST_REQUEST_TIME.get(host, 0.0)
    elapsed = now - last
    if elapsed < REQUEST_DELAY_SEC:
        time.sleep(REQUEST_DELAY_SEC - elapsed)
    _LAST_REQUEST_TIME[host] = time.time()


def is_allowed_by_robots(session: requests.Session, url: str) -> bool:
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    if base not in _ROBOTS_CACHE:
        rp_parser = RobotFileParser()
        try:
            resp = session.get(f"{base}/robots.txt", timeout=5)
            if resp.status_code == 200:
                rp_parser.parse(resp.text.splitlines())
                _ROBOTS_CACHE[base] = rp_parser
            else:
                _ROBOTS_CACHE[base] = None
        except (requests.RequestException, OSError, ValueError):
            _ROBOTS_CACHE[base] = None
    rp: RobotFileParser | None = _ROBOTS_CACHE[base]
    if rp is None:
        return True
    try:
        return rp.can_fetch(USER_AGENT, url)
    except (TypeError, ValueError):
        return True


def polite_get(
    session: requests.Session,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    check_robots: bool = True,
    timeout: int = 8,
    max_bytes: int = 4_000_000,
) -> requests.Response | None:
    if check_robots and not is_allowed_by_robots(session, url):
        return None
    host = urlparse(url).netloc
    _polite_wait(host)
    try:
        resp = session.get(url, headers=headers, timeout=timeout, stream=True)
        if resp.status_code != 200:
            resp.close()
            return None
        content_len = int(resp.headers.get("Content-Length") or 0)
        if content_len > max_bytes:
            resp.close()
            return None
        chunks = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65536):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total > max_bytes:
                break
        resp._content = b"".join(chunks)
        resp.close()
        return resp
    except (requests.RequestException, OSError, ValueError):
        return None


def extract_html_text(html: str, max_chars: int = 8000) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav"]):
        tag.decompose()
    paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all(["p", "li", "h1", "h2", "h3"])]
    text = "\n".join(line for line in paragraphs if len(line) > 20)
    if not text:
        text = soup.get_text(" ", strip=True)
    return text[:max_chars].strip()


def extract_pdf_text(pdf_bytes: bytes, max_pages: int = 12, max_chars: int = 15000) -> str:
    text_parts: list[str] = []
    try:
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        for page in reader.pages[:max_pages]:
            extracted = page.extract_text() or ""
            if extracted.strip():
                text_parts.append(extracted.strip())
    except Exception:
        logger.debug("pypdf extraction failed", exc_info=True)

    joined = "\n".join(text_parts).strip()
    if len(joined) >= 200:
        return joined[:max_chars]

    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            for pdf_page in pdf.pages[:max_pages]:
                extracted = pdf_page.extract_text() or ""
                if extracted.strip():
                    text_parts.append(extracted.strip())
        joined = "\n".join(text_parts).strip()
    except Exception:
        logger.debug("pdfplumber extraction failed", exc_info=True)

    return joined[:max_chars]
