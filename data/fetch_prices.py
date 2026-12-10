"""Fetch daily prices and fundamental statements from Yahoo Finance."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import pandas as pd
import yfinance as yf

from core.config import BENCHMARK_TICKER, TICKERS, UNIVERSE
from core.db import get_conn, update_source_status, upsert_document, utc_now_iso

logger = logging.getLogger(__name__)


def _format_number(val: object) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "N/A"
    if isinstance(val, (int, float)):
        if abs(val) >= 1e7:
            return f"{val / 1e7:.2f} Cr"
        return f"{val:.2f}"
    return str(val)


def fetch_prices_for_ticker(ticker: str, period: str = "3y") -> int:
    """Download daily OHLCV history for a single ticker or index and store in SQLite."""
    fetched_at = utc_now_iso()
    df = yf.download(ticker, period=period, interval="1d", progress=False, auto_adjust=True)
    if df is None or df.empty:
        return 0

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    rows = []
    for idx, row in df.iterrows():
        dt = idx.strftime("%Y-%m-%d") if hasattr(idx, "strftime") else str(idx)[:10]
        close_val = row.get("Close")
        if close_val is None or pd.isna(close_val):
            continue
        rows.append(
            (
                ticker,
                dt,
                float(row["Open"]) if pd.notna(row.get("Open")) else None,
                float(row["High"]) if pd.notna(row.get("High")) else None,
                float(row["Low"]) if pd.notna(row.get("Low")) else None,
                float(close_val),
                float(row["Volume"]) if pd.notna(row.get("Volume")) else 0.0,
                fetched_at,
            )
        )

    with get_conn() as conn:
        conn.executemany(
            """
            INSERT OR REPLACE INTO prices (
                ticker, date, open, high, low, close, volume, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    return len(rows)


def fetch_fundamentals_for_ticker(ticker: str) -> int:
    """Fetch company profile and financial statements from yfinance as text documents."""
    fetched_at = utc_now_iso()
    published_at = datetime.now(UTC).strftime("%Y-%m-%dT00:00:00Z")
    t_obj = yf.Ticker(ticker)
    inserted = 0

    try:
        info = t_obj.info or {}
    except (OSError, ValueError, KeyError, RuntimeError):
        info = {}

    if info:
        meta = UNIVERSE.get(ticker, {})
        lines = [
            f"Company: {info.get('longName') or meta.get('name', ticker)} ({ticker})",
            f"Sector: {info.get('sector') or meta.get('sector', 'N/A')}",
            f"Industry: {info.get('industry', 'N/A')}",
            f"Market Cap: {_format_number(info.get('marketCap'))}",
            f"Current Price: {_format_number(info.get('currentPrice') or info.get('regularMarketPrice'))} INR",
            f"52 Week High: {_format_number(info.get('fiftyTwoWeekHigh'))} INR",
            f"52 Week Low: {_format_number(info.get('fiftyTwoWeekLow'))} INR",
            f"Trailing PE: {_format_number(info.get('trailingPE'))}",
            f"Forward PE: {_format_number(info.get('forwardPE'))}",
            f"Price to Book: {_format_number(info.get('priceToBook'))}",
            f"Return on Equity: {_format_number(info.get('returnOnEquity'))}",
            f"Profit Margins: {_format_number(info.get('profitMargins'))}",
            f"Revenue Growth: {_format_number(info.get('revenueGrowth'))}",
            f"Earnings Growth: {_format_number(info.get('earningsGrowth'))}",
            f"Debt to Equity: {_format_number(info.get('debtToEquity'))}",
            f"Dividend Yield: {_format_number(info.get('dividendYield'))}",
            f"Business Summary: {str(info.get('longBusinessSummary', ''))[:1500]}",
        ]
        url = f"https://finance.yahoo.com/quote/{ticker}"
        with get_conn() as conn:
            _, is_new = upsert_document(
                conn,
                ticker=ticker,
                source="Yahoo Finance",
                source_type="fundamentals",
                url=url,
                title=f"{meta.get('name', ticker)} Fundamental Snapshot",
                published_at=published_at,
                fetched_at=fetched_at,
                text="\n".join(lines),
                trust_score=0.85,
                safety_status="trusted",
                safety_reason="Structured market fundamentals from Yahoo Finance",
            )
            if is_new:
                inserted += 1

    for stmt_name, attr in [
        ("Quarterly Income Statement", "quarterly_income_stmt"),
        ("Annual Income Statement", "income_stmt"),
        ("Balance Sheet", "balance_sheet"),
        ("Cash Flow", "cashflow"),
    ]:
        try:
            df = getattr(t_obj, attr, None)
            if df is None or df.empty:
                continue
            cols = list(df.columns)[:4]
            stmt_lines = [f"{ticker} {stmt_name} (values in INR):"]
            for metric in df.index[:15]:
                vals = [f"{str(c)[:10]}={_format_number(df.loc[metric, c])}" for c in cols]
                stmt_lines.append(f"- {metric}: " + ", ".join(vals))
            with get_conn() as conn:
                _, is_new = upsert_document(
                    conn,
                    ticker=ticker,
                    source="Yahoo Finance",
                    source_type="fundamentals",
                    url=f"https://finance.yahoo.com/quote/{ticker}/financials",
                    title=f"{ticker} {stmt_name}",
                    published_at=published_at,
                    fetched_at=fetched_at,
                    text="\n".join(stmt_lines),
                    trust_score=0.85,
                    safety_status="trusted",
                    safety_reason="Financial statement from Yahoo Finance",
                )
                if is_new:
                    inserted += 1
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            logger.debug("Statement %s failed for %s: %s", stmt_name, ticker, exc)

    return inserted


def fetch_all_prices_and_fundamentals(period: str = "3y") -> dict[str, int]:
    """Fetch prices for benchmark + universe and fundamentals for universe."""
    counts: dict[str, int] = {}
    price_errors = []
    fund_errors = []
    total_price_rows = 0
    total_fund_docs = 0

    all_symbols = [BENCHMARK_TICKER, *TICKERS]
    for sym in all_symbols:
        try:
            n = fetch_prices_for_ticker(sym, period=period)
            counts[f"price:{sym}"] = n
            total_price_rows += n
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            counts[f"price:{sym}"] = 0
            price_errors.append(f"{sym}: {exc}")

    for sym in TICKERS:
        try:
            n = fetch_fundamentals_for_ticker(sym)
            counts[f"fundamentals:{sym}"] = n
            total_fund_docs += n
        except (OSError, ValueError, KeyError, RuntimeError) as exc:
            counts[f"fundamentals:{sym}"] = 0
            fund_errors.append(f"{sym}: {exc}")

    with get_conn() as conn:
        existing_fund = conn.execute(
            "SELECT COUNT(*) AS c FROM documents WHERE source_type = 'fundamentals'"
        ).fetchone()["c"]
        update_source_status(
            conn,
            "yfinance_prices",
            status="ok" if total_price_rows > 0 else "error",
            doc_count=total_price_rows,
            error_message="; ".join(price_errors[:3]),
        )
        update_source_status(
            conn,
            "yfinance_fundamentals",
            status="ok" if (total_fund_docs + existing_fund) > 0 else "error",
            doc_count=existing_fund,
            error_message="; ".join(fund_errors[:3]),
        )

    return counts
