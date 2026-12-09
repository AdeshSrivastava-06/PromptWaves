"""SQLite database schema and connection helpers."""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from core.config import DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()


def make_doc_id(source: str, ticker: str, url: str, published_at: str, c_hash: str) -> str:
    raw = f"{source}|{ticker}|{url}|{published_at}|{c_hash[:16]}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
                doc_id TEXT PRIMARY KEY,
                ticker TEXT NOT NULL,
                source TEXT NOT NULL,
                source_type TEXT NOT NULL,
                url TEXT NOT NULL,
                title TEXT DEFAULT '',
                published_at TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                text TEXT NOT NULL,
                trust_score REAL DEFAULT 0.5,
                safety_status TEXT DEFAULT 'pending',
                safety_reason TEXT DEFAULT ''
            );

            CREATE INDEX IF NOT EXISTS idx_docs_ticker_pub
                ON documents(ticker, published_at);
            CREATE INDEX IF NOT EXISTS idx_docs_hash
                ON documents(content_hash);
            CREATE INDEX IF NOT EXISTS idx_docs_safety
                ON documents(safety_status);

            CREATE TABLE IF NOT EXISTS prices (
                ticker TEXT NOT NULL,
                date TEXT NOT NULL,
                open REAL,
                high REAL,
                low REAL,
                close REAL NOT NULL,
                volume REAL,
                fetched_at TEXT NOT NULL,
                PRIMARY KEY (ticker, date)
            );

            CREATE INDEX IF NOT EXISTS idx_prices_ticker_date
                ON prices(ticker, date);

            CREATE TABLE IF NOT EXISTS quarantine (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id TEXT,
                ticker TEXT NOT NULL,
                source TEXT NOT NULL,
                source_type TEXT NOT NULL,
                url TEXT NOT NULL,
                title TEXT DEFAULT '',
                published_at TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                text TEXT NOT NULL,
                reason TEXT NOT NULL,
                layer TEXT NOT NULL,
                quarantined_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS forecasts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticker TEXT NOT NULL,
                as_of TEXT NOT NULL,
                data_timestamp TEXT NOT NULL,
                horizon TEXT NOT NULL,
                direction TEXT NOT NULL,
                base_prob REAL NOT NULL,
                adjustment REAL NOT NULL,
                probability REAL NOT NULL,
                input_hash TEXT NOT NULL,
                model_versions TEXT NOT NULL,
                citation_pass_rate REAL DEFAULT 1.0,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_forecasts_ticker_time
                ON forecasts(ticker, created_at);

            CREATE TABLE IF NOT EXISTS source_status (
                source_name TEXT PRIMARY KEY,
                last_success_at TEXT,
                last_attempt_at TEXT NOT NULL,
                doc_count INTEGER DEFAULT 0,
                status TEXT NOT NULL,
                error_message TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS llm_cache (
                cache_key TEXT PRIMARY KEY,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                response_text TEXT NOT NULL,
                prompt_tokens INTEGER DEFAULT 0,
                completion_tokens INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS llm_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                prompt_tokens INTEGER DEFAULT 0,
                completion_tokens INTEGER DEFAULT 0,
                cached INTEGER DEFAULT 0,
                status TEXT NOT NULL,
                error_message TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
            """
        )


def upsert_document(
    conn: sqlite3.Connection,
    *,
    ticker: str,
    source: str,
    source_type: str,
    url: str,
    title: str,
    published_at: str,
    fetched_at: str,
    text: str,
    trust_score: float = 0.5,
    safety_status: str = "pending",
    safety_reason: str = "",
) -> tuple[str, bool]:
    """Insert document if content_hash is new for this ticker. Returns (doc_id, inserted)."""
    clean_text = (text or "").strip()
    if not clean_text:
        return "", False
    c_hash = content_hash(clean_text)
    row = conn.execute(
        "SELECT doc_id FROM documents WHERE content_hash = ? AND ticker = ?",
        (c_hash, ticker),
    ).fetchone()
    if row:
        return row["doc_id"], False

    q_row = conn.execute(
        "SELECT doc_id FROM quarantine WHERE content_hash = ? AND ticker = ?",
        (c_hash, ticker),
    ).fetchone()
    if q_row:
        return q_row["doc_id"] or "", False

    doc_id = make_doc_id(source, ticker, url, published_at, c_hash)
    conn.execute(
        """
        INSERT OR IGNORE INTO documents (
            doc_id, ticker, source, source_type, url, title,
            published_at, fetched_at, content_hash, text,
            trust_score, safety_status, safety_reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            doc_id,
            ticker,
            source,
            source_type,
            url,
            title[:500],
            published_at,
            fetched_at,
            c_hash,
            clean_text,
            trust_score,
            safety_status,
            safety_reason,
        ),
    )
    return doc_id, True


def update_source_status(
    conn: sqlite3.Connection,
    source_name: str,
    *,
    status: str,
    doc_count: int = 0,
    error_message: str = "",
) -> None:
    now = utc_now_iso()
    existing = conn.execute(
        "SELECT last_success_at, doc_count FROM source_status WHERE source_name = ?",
        (source_name,),
    ).fetchone()
    last_success = now if status == "ok" else (existing["last_success_at"] if existing else None)
    total_count = doc_count if doc_count > 0 else (existing["doc_count"] if existing else 0)
    conn.execute(
        """
        INSERT INTO source_status (
            source_name, last_success_at, last_attempt_at, doc_count, status, error_message
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(source_name) DO UPDATE SET
            last_success_at = excluded.last_success_at,
            last_attempt_at = excluded.last_attempt_at,
            doc_count = excluded.doc_count,
            status = excluded.status,
            error_message = excluded.error_message
        """,
        (source_name, last_success, now, total_count, status, error_message[:500]),
    )
