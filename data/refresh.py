"""Incremental data refresh and live-on-request freshness checks.

Usage: python -m data.refresh
"""

from __future__ import annotations

import json
import logging
import shutil
from datetime import UTC, datetime

from core.config import (
    BENCHMARK_TICKER,
    DB_PATH,
    NEWS_MAX_AGE_MINUTES,
    PRICE_MAX_AGE_MINUTES,
    SNAPSHOT_DIR,
)
from core.db import get_conn, init_db
from data.fetch_macro import fetch_all_macro
from data.fetch_news import fetch_all_news, fetch_news_for_ticker
from data.fetch_prices import fetch_all_prices_and_fundamentals, fetch_prices_for_ticker

logger = logging.getLogger(__name__)


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        return None


def get_snapshot_info() -> dict:
    meta_file = SNAPSHOT_DIR / "snapshot_meta.json"
    if meta_file.exists():
        try:
            return json.loads(meta_file.read_text(encoding="utf-8"))
        except Exception:
            logger.debug("Failed reading snapshot metadata", exc_info=True)
    return {"snapshot_at": None}


def restore_snapshot_if_needed() -> bool:
    """Restore bundled snapshot DB if live DB does not exist yet. Returns True if restored."""
    if DB_PATH.exists():
        return False
    snap_db = SNAPSHOT_DIR / "research.db"
    if snap_db.exists():
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snap_db, DB_PATH)
        return True
    init_db()
    return False


def check_freshness(ticker: str) -> dict:
    """Return age in minutes for prices and news of a ticker."""
    now = datetime.now(UTC)
    with get_conn() as conn:
        p_row = conn.execute(
            "SELECT MAX(fetched_at) AS ts FROM prices WHERE ticker = ?", (ticker,)
        ).fetchone()
        n_row = conn.execute(
            "SELECT MAX(fetched_at) AS ts FROM documents WHERE ticker = ? AND source_type = 'news'",
            (ticker,),
        ).fetchone()

    p_dt = _parse_iso(p_row["ts"] if p_row else None)
    n_dt = _parse_iso(n_row["ts"] if n_row else None)
    p_age = (now - p_dt).total_seconds() / 60.0 if p_dt else 9999.0
    n_age = (now - n_dt).total_seconds() / 60.0 if n_dt else 9999.0

    return {
        "price_fetched_at": p_row["ts"] if p_row else None,
        "news_fetched_at": n_row["ts"] if n_row else None,
        "price_age_min": round(p_age, 1),
        "news_age_min": round(n_age, 1),
        "price_stale": p_age > PRICE_MAX_AGE_MINUTES,
        "news_stale": n_age > NEWS_MAX_AGE_MINUTES,
    }


def ensure_fresh_data(ticker: str) -> dict:
    """Refresh prices if >15 min old or news if >30 min old. Falls back gracefully if offline."""
    restore_snapshot_if_needed()
    freshness = check_freshness(ticker)
    refreshed_prices = False
    refreshed_news = False
    used_fallback = False
    errors: list[str] = []

    if freshness["price_stale"]:
        try:
            n_bench = fetch_prices_for_ticker(BENCHMARK_TICKER, period="5d")
            n_tick = fetch_prices_for_ticker(ticker, period="5d")
            refreshed_prices = (n_bench > 0 or n_tick > 0)
            if not refreshed_prices:
                used_fallback = True
        except (OSError, RuntimeError, ValueError) as exc:
            used_fallback = True
            errors.append(f"price refresh failed: {exc}")

    if freshness["news_stale"]:
        try:
            fetch_news_for_ticker(ticker, max_items=6)
            refreshed_news = True
        except (OSError, RuntimeError, ValueError) as exc:
            used_fallback = True
            errors.append(f"news refresh failed: {exc}")

    updated = check_freshness(ticker)
    snap = get_snapshot_info()
    return {
        **updated,
        "refreshed_prices": refreshed_prices,
        "refreshed_news": refreshed_news,
        "used_fallback": used_fallback,
        "snapshot_at": snap.get("snapshot_at"),
        "errors": errors,
    }


def refresh_all() -> None:
    init_db()
    fetch_all_prices_and_fundamentals(period="1mo")
    fetch_all_news()
    fetch_all_macro()


if __name__ == "__main__":
    print("Refreshing market prices, news, and macro data...")
    refresh_all()
    print("Refresh complete.")
