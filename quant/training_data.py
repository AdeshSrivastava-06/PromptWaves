"""Fetch wider Nifty 50 historical prices into a separate SQLite table for quant training.

Usage: python -m quant.training_data
"""

from __future__ import annotations

import pandas as pd
import yfinance as yf

from core.config import BENCHMARK_TICKER
from core.db import get_conn, utc_now_iso

# Nifty 50 constituents (.NS suffix) for wider quantitative training only.
# The app and LLM debate universe remain strictly the 12 companies in core/config.py.
NIFTY50_CONSTITUENTS: list[str] = [
    "ADANIENT.NS",
    "ADANIPORTS.NS",
    "APOLLOHOSP.NS",
    "ASIANPAINT.NS",
    "AXISBANK.NS",
    "BAJAJ-AUTO.NS",
    "BAJFINANCE.NS",
    "BAJAJFINSV.NS",
    "BEL.NS",
    "BHARTIARTL.NS",
    "BPCL.NS",
    "BRITANNIA.NS",
    "CIPLA.NS",
    "COALINDIA.NS",
    "DRREDDY.NS",
    "EICHERMOT.NS",
    "GRASIM.NS",
    "HCLTECH.NS",
    "HDFCBANK.NS",
    "HDFCLIFE.NS",
    "HEROMOTOCO.NS",
    "HINDALCO.NS",
    "HINDUNILVR.NS",
    "ICICIBANK.NS",
    "INDUSINDBK.NS",
    "INFY.NS",
    "ITC.NS",
    "JSWSTEEL.NS",
    "KOTAKBANK.NS",
    "LT.NS",
    "M&M.NS",
    "MARUTI.NS",
    "NESTLEIND.NS",
    "NTPC.NS",
    "ONGC.NS",
    "POWERGRID.NS",
    "RELIANCE.NS",
    "SBILIFE.NS",
    "SBIN.NS",
    "SHRIRAMFIN.NS",
    "SUNPHARMA.NS",
    "TATACONSUM.NS",
    "TATAMOTORS.NS",
    "TATASTEEL.NS",
    "TCS.NS",
    "TECHM.NS",
    "TITAN.NS",
    "TRENT.NS",
    "ULTRACEMCO.NS",
    "WIPRO.NS",
]

MIN_HISTORY_ROWS = 500


def init_quant_training_table() -> None:
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS quant_training_prices (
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
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_qtp_ticker_date
                ON quant_training_prices(ticker, date);
            """
        )


def fetch_wider_nifty_history(period: str = "6y", min_rows: int = MIN_HISTORY_ROWS) -> dict:
    """Download >=5y daily OHLCV for Nifty 50 constituents + ^NSEI into quant_training_prices."""
    init_quant_training_table()
    fetched_at = utc_now_iso()
    symbols = [BENCHMARK_TICKER, *NIFTY50_CONSTITUENTS]
    kept: dict[str, int] = {}
    dropped: dict[str, str] = {}

    df_all = yf.download(
        symbols,
        period=period,
        interval="1d",
        group_by="ticker",
        progress=False,
        auto_adjust=True,
        threads=True,
    )

    if df_all is None or df_all.empty:
        return {"kept": kept, "dropped": {"ALL": "yfinance returned empty DataFrame"}}

    rows_to_insert: list[tuple] = []
    for sym in symbols:
        try:
            if isinstance(df_all.columns, pd.MultiIndex):
                if sym not in df_all.columns.get_level_values(0):
                    dropped[sym] = "Missing from yfinance download"
                    continue
                sub = df_all[sym].dropna(subset=["Close"])
            else:
                sub = df_all.dropna(subset=["Close"])

            if len(sub) < min_rows:
                dropped[sym] = f"Too few rows ({len(sub)} < {min_rows})"
                continue

            count = 0
            for idx, r in sub.iterrows():
                close_v = r.get("Close")
                if close_v is None or pd.isna(close_v):
                    continue
                dt = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
                rows_to_insert.append(
                    (
                        sym,
                        dt,
                        float(r["Open"]) if pd.notna(r.get("Open")) else None,
                        float(r["High"]) if pd.notna(r.get("High")) else None,
                        float(r["Low"]) if pd.notna(r.get("Low")) else None,
                        float(close_v),
                        float(r["Volume"]) if pd.notna(r.get("Volume")) else 0.0,
                        fetched_at,
                    )
                )
                count += 1
            kept[sym] = count
        except (KeyError, ValueError, TypeError) as exc:
            dropped[sym] = str(exc)

    if rows_to_insert:
        with get_conn() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO quant_training_prices (
                    ticker, date, open, high, low, close, volume, fetched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_insert,
            )

    return {"kept": kept, "dropped": dropped}


def load_quant_training_panel() -> pd.DataFrame:
    """Load wider Nifty 50 historical panel from quant_training_prices (with prices fallback)."""
    init_quant_training_table()
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT ticker, date, close, volume FROM quant_training_prices ORDER BY date ASC"
        ).fetchall()
        if not rows:
            rows = conn.execute(
                "SELECT ticker, date, close, volume FROM prices ORDER BY date ASC"
            ).fetchall()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    df["date"] = pd.to_datetime(df["date"])
    return df


if __name__ == "__main__":
    res = fetch_wider_nifty_history(period="6y")
    print(f"Kept {len(res['kept'])} tickers; Dropped {len(res['dropped'])} tickers.")
    for t, reason in res["dropped"].items():
        print(f"  DROPPED {t}: {reason}")
