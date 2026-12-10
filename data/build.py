"""Build the real-data SQLite database and save a fallback snapshot.

Usage: python -m data.build
"""

from __future__ import annotations

import json
import shutil

from core.config import BENCHMARK_TICKER, DB_PATH, SNAPSHOT_DIR, TICKERS
from core.db import get_conn, init_db, utc_now_iso
from data.fetch_filings import fetch_all_filings
from data.fetch_macro import fetch_all_macro
from data.fetch_news import fetch_all_news
from data.fetch_prices import fetch_all_prices_and_fundamentals
from data.fetch_social import fetch_all_social


def save_snapshot() -> None:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        shutil.copy2(DB_PATH, SNAPSHOT_DIR / "research.db")
    meta = {"snapshot_at": utc_now_iso(), "db_file": "research.db"}
    (SNAPSHOT_DIR / "snapshot_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


def print_summary() -> list[str]:
    dropped: list[str] = []
    with get_conn() as conn:
        print("\n=== SOURCE STATUS ===")
        for row in conn.execute(
            "SELECT source_name, status, doc_count, last_success_at, error_message FROM source_status ORDER BY source_name"
        ):
            print(
                f"- {row['source_name']}: status={row['status']}, count={row['doc_count']}, "
                f"last_ok={row['last_success_at']}, err={row['error_message'] or 'none'}"
            )

        print("\n=== PER-TICKER SUMMARY ===")
        for ticker in [BENCHMARK_TICKER, *TICKERS]:
            p_cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM prices WHERE ticker = ?", (ticker,)
            ).fetchone()["c"]
            d_cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM documents WHERE ticker = ?", (ticker,)
            ).fetchone()["c"]
            print(f"- {ticker:14s} | price_rows={p_cnt:4d} | docs={d_cnt:3d}")
            if ticker != BENCHMARK_TICKER and (p_cnt < 200 or d_cnt < 2):
                dropped.append(f"{ticker} (prices={p_cnt}, docs={d_cnt})")

        print("\n=== DOCUMENT COUNTS BY SOURCE_TYPE ===")
        for row in conn.execute(
            "SELECT source_type, COUNT(*) AS c FROM documents GROUP BY source_type ORDER BY c DESC"
        ):
            print(f"- {row['source_type']}: {row['c']}")

    if dropped:
        print("\nWARNING - Tickers with low data:", ", ".join(dropped))
    else:
        print("\nAll 12 universe tickers meet minimum data thresholds.")
    return dropped


def main() -> None:
    print("Initializing database...")
    init_db()

    print("1/5 Fetching prices and fundamentals (yfinance)...")
    fetch_all_prices_and_fundamentals(period="3y")

    print("2/5 Fetching corporate filings (NSE / BSE / IR)...")
    fetch_all_filings()

    print("3/5 Fetching financial news RSS...")
    fetch_all_news()

    print("4/5 Fetching macro releases (RBI / SEBI / CPI)...")
    fetch_all_macro()

    print("5/5 Fetching social RSS (Reddit)...")
    fetch_all_social()

    print_summary()
    save_snapshot()
    print(f"\nSnapshot saved to {SNAPSHOT_DIR}")


if __name__ == "__main__":
    main()
