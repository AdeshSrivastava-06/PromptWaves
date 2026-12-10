"""FastAPI backend for SignalDesk."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agents.debate import analyze_ticker
from core.config import (
    BACKGROUND_REFRESH_MINUTES,
    BENCHMARK_TICKER,
    RISK_DISCLOSURE,
    ROOT_DIR,
    TICKERS,
    UNIVERSE,
)
from core.db import get_conn, init_db, upsert_document, utc_now_iso
from core.llm_client import initialize_model_catalog, llm_health
from core.retrieval import index_documents
from data.refresh import (
    ensure_fresh_data,
    get_snapshot_info,
    refresh_all,
    restore_snapshot_if_needed,
)
from portfolio.engine import build_paper_portfolio, export_portfolio_outputs
from quant.model import load_price_panel, run_walk_forward_backtest
from safety.pipeline import evaluate_single_document, run_safety_pipeline

logger = logging.getLogger(__name__)


class FeedItemRequest(BaseModel):
    ticker: str = ""
    title: str = ""
    text: str
    source: str = "Live Feed Input"
    url: str = "https://local.feed/item"
    published_at: str | None = None


class RerunRequest(BaseModel):
    doc_id: str | None = None


def _detect_ticker(text: str) -> str | None:
    low = (text or "").lower()
    for t, meta in UNIVERSE.items():
        for alias in meta["aliases"]:
            if alias.lower() in low:
                return t
    return None


async def _background_refresh_loop() -> None:
    while True:
        await asyncio.sleep(BACKGROUND_REFRESH_MINUTES * 60)
        try:
            await asyncio.to_thread(refresh_all)
            await asyncio.to_thread(run_safety_pipeline, use_llm=True, limit=50)
            await asyncio.to_thread(index_documents)
        except Exception:
            logger.debug("Background refresh loop failed", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    restore_snapshot_if_needed()
    init_db()
    await asyncio.to_thread(initialize_model_catalog)
    warm_task = asyncio.create_task(asyncio.to_thread(run_walk_forward_backtest))
    task = asyncio.create_task(_background_refresh_loop())
    try:
        yield
    finally:
        warm_task.cancel()
        task.cancel()


app = FastAPI(
    title="SignalDesk API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "timestamp": utc_now_iso(), "disclosure": RISK_DISCLOSURE}


@app.get("/health/llm")
def llm_health_endpoint() -> dict:
    return {"providers": llm_health(), "timestamp": utc_now_iso()}


@app.get("/status")
def status() -> dict:
    restore_snapshot_if_needed()
    with get_conn() as conn:
        sources = [dict(r) for r in conn.execute("SELECT * FROM source_status ORDER BY source_name")]
        doc_counts = [
            dict(r)
            for r in conn.execute(
                "SELECT source_type, safety_status, COUNT(*) AS count FROM documents GROUP BY source_type, safety_status"
            )
        ]
        q_count = conn.execute("SELECT COUNT(*) AS c FROM quarantine").fetchone()["c"]
        f_count = conn.execute("SELECT COUNT(*) AS c FROM forecasts").fetchone()["c"]
        p_count = conn.execute("SELECT COUNT(*) AS c FROM prices").fetchone()["c"]

    return {
        "sources": sources,
        "document_counts": doc_counts,
        "quarantine_count": q_count,
        "forecast_count": f_count,
        "price_rows": p_count,
        "snapshot": get_snapshot_info(),
        "llm": llm_health(),
        "disclosure": RISK_DISCLOSURE,
    }


@app.get("/analyze/{ticker}")
@app.post("/analyze/{ticker}")
def analyze(ticker: str) -> dict:
    if ticker not in UNIVERSE:
        raise HTTPException(status_code=404, detail=f"Unknown ticker: {ticker}. Valid: {TICKERS}")
    freshness = ensure_fresh_data(ticker)
    run_safety_pipeline(use_llm=True, limit=40)
    index_documents(ticker=ticker)
    result = analyze_ticker(ticker, save=True)
    result["freshness"] = freshness
    return result


@app.get("/portfolio")
def portfolio() -> dict:
    res = build_paper_portfolio()
    export_portfolio_outputs(res)
    res["disclosure"] = RISK_DISCLOSURE
    return res


@app.post("/feed/add")
def feed_add(item: FeedItemRequest) -> dict:
    ticker = item.ticker.strip()
    if not ticker or ticker.upper() == "AUTO":
        detected = _detect_ticker(f"{item.title} {item.text}")
        if not detected:
            return {
                "needs_ticker_selection": True,
                "valid_tickers": TICKERS,
                "message": "No company detected in item. Please select a ticker.",
            }
        ticker = detected

    if ticker not in UNIVERSE and ticker not in ("MACRO", "MARKET"):
        raise HTTPException(status_code=400, detail=f"Invalid ticker: {ticker}")

    now = utc_now_iso()
    pub_at = item.published_at or now
    with get_conn() as conn:
        doc_id, is_new = upsert_document(
            conn,
            ticker=ticker,
            source=item.source or "Live Feed Input",
            source_type="live_feed",
            url=item.url or "https://local.feed/item",
            title=item.title or "Live Feed Item",
            published_at=pub_at,
            fetched_at=now,
            text=item.text,
            trust_score=0.35,
            safety_status="pending",
        )

    if not doc_id:
        raise HTTPException(status_code=400, detail="Empty item text")

    safety_res = evaluate_single_document(doc_id, use_llm=True)
    if safety_res.get("status") == "trusted":
        index_documents(ticker=ticker)

    return {
        "needs_ticker_selection": False,
        "doc_id": doc_id,
        "ticker": ticker,
        "is_new": is_new,
        "safety_verdict": safety_res,
    }


@app.post("/rerun/{ticker}")
def rerun(ticker: str, body: RerunRequest | None = None) -> dict:
    if ticker not in UNIVERSE:
        raise HTTPException(status_code=404, detail=f"Unknown ticker: {ticker}")

    with get_conn() as conn:
        prev_row = conn.execute(
            "SELECT probability, direction, adjustment, result_json FROM forecasts WHERE ticker = ? ORDER BY id DESC LIMIT 1",
            (ticker,),
        ).fetchone()
        safety_info = None
        if body and body.doc_id:
            s_row = conn.execute(
                "SELECT doc_id, safety_status, safety_reason, title, source FROM documents WHERE doc_id = ?",
                (body.doc_id,),
            ).fetchone()
            if s_row:
                safety_info = dict(s_row)

    freshness = ensure_fresh_data(ticker)
    run_safety_pipeline(use_llm=True, limit=30)
    index_documents(ticker=ticker)
    new_res = analyze_ticker(ticker, save=True)
    new_res["freshness"] = freshness

    prev_prob = float(prev_row["probability"]) if prev_row else None
    new_prob = float(new_res["probability"])
    delta = round(new_prob - prev_prob, 4) if prev_prob is not None else 0.0

    if safety_info and safety_info["safety_status"] == "quarantined":
        why = (
            f"Submitted item was QUARANTINED ({safety_info['safety_reason']}), "
            "so it was excluded from retrieval and debate."
        )
    elif prev_prob is None:
        why = "Initial forecast generated from verified sources."
    elif abs(delta) < 0.001:
        why = "Forecast unchanged; new verified evidence did not alter the judge's bounded adjustment."
    else:
        why = (
            f"Probability moved by {delta*100:+.1f} percentage points based on verified evidence: "
            f"{new_res['thesis']}"
        )

    return {
        "ticker": ticker,
        "safety_verdict": safety_info,
        "evidence_used_count": len(new_res.get("cited_claims", [])),
        "previous_probability": prev_prob,
        "new_probability": new_prob,
        "delta": delta,
        "what_changed_and_why": why,
        "forecast": new_res,
    }


@app.get("/overview")
def overview() -> dict:
    restore_snapshot_if_needed()
    with get_conn() as conn:
        price_rows = {
            r["ticker"]: dict(r)
            for r in conn.execute(
                """
                SELECT p.ticker, p.date, p.close, p.fetched_at
                FROM prices p
                INNER JOIN (
                    SELECT ticker, MAX(date) AS max_d FROM prices GROUP BY ticker
                ) m ON p.ticker = m.ticker AND p.date = m.max_d
                """
            ).fetchall()
        }
        doc_counts = {
            r["ticker"]: r["c"]
            for r in conn.execute(
                "SELECT ticker, COUNT(*) AS c FROM documents WHERE safety_status != 'quarantined' GROUP BY ticker"
            ).fetchall()
        }
        forecasts = {}
        for t in TICKERS:
            row = conn.execute(
                "SELECT result_json FROM forecasts WHERE ticker = ? ORDER BY id DESC LIMIT 1",
                (t,),
            ).fetchone()
            if row:
                forecasts[t] = json.loads(row["result_json"])

    rows = []
    for t in TICKERS:
        meta = UNIVERSE[t]
        fc = forecasts.get(t)
        pr = price_rows.get(t, {})
        rows.append(
            {
                "ticker": t,
                "name": meta["name"],
                "sector": meta["sector"],
                "close": round(pr["close"], 2) if pr.get("close") else None,
                "price_date": pr.get("date"),
                "price_fetched_at": pr.get("fetched_at"),
                "direction": fc["direction"] if fc else None,
                "probability": fc["probability"] if fc else None,
                "base_probability": fc["base_probability"] if fc else None,
                "adjustment": fc["adjustment"] if fc else None,
                "citation_pass_rate": fc["debate"]["overall_citation_pass_rate"] if fc else None,
                "as_of": fc["as_of"] if fc else None,
                "verified_docs": doc_counts.get(t, 0),
            }
        )

    bt = run_walk_forward_backtest()
    return {"companies": rows, "backtest": bt, "disclosure": RISK_DISCLOSURE}


@app.get("/forecasts/{ticker}")
def get_saved_forecast(ticker: str) -> dict:
    if ticker not in UNIVERSE:
        raise HTTPException(status_code=404, detail=f"Unknown ticker: {ticker}")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT result_json FROM forecasts WHERE ticker = ? ORDER BY id DESC LIMIT 1",
            (ticker,),
        ).fetchone()
    if not row:
        return {"found": False, "ticker": ticker, "forecast": None}
    return {"found": True, "ticker": ticker, "forecast": json.loads(row["result_json"])}


@app.get("/prices/{ticker}")
def get_prices(ticker: str) -> dict:
    if ticker not in UNIVERSE:
        raise HTTPException(status_code=404, detail=f"Unknown ticker: {ticker}")
    panel = load_price_panel([ticker])
    if panel.empty:
        return {"ticker": ticker, "series": []}
    piv = panel.pivot_table(index="date", columns="ticker", values="close").dropna()
    if ticker not in piv.columns or BENCHMARK_TICKER not in piv.columns or piv.empty:
        return {"ticker": ticker, "series": []}
    s0 = float(piv[ticker].iloc[0])
    b0 = float(piv[BENCHMARK_TICKER].iloc[0])
    series = []
    for dt, row in piv.iterrows():
        s_val = float(row[ticker])
        b_val = float(row[BENCHMARK_TICKER])
        series.append(
            {
                "date": dt.strftime("%Y-%m-%d"),
                "stock_close": round(s_val, 2),
                "nifty_close": round(b_val, 2),
                "stock_rebased": round((s_val / s0) * 100.0, 2),
                "nifty_rebased": round((b_val / b0) * 100.0, 2),
            }
        )
    return {"ticker": ticker, "series": series}


@app.get("/quarantine")
def get_quarantine() -> dict:
    with get_conn() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT id, doc_id, ticker, source, source_type, title, layer, reason, quarantined_at "
                "FROM quarantine ORDER BY id DESC LIMIT 200"
            ).fetchall()
        ]
    return {"items": rows, "count": len(rows)}


@app.post("/refresh")
def trigger_refresh() -> dict:
    refresh_all()
    safety_summary = run_safety_pipeline(use_llm=True, limit=50)
    indexed = index_documents()
    return {"status": "ok", "safety": safety_summary, "indexed_chunks": indexed}


_DIST_DIR = ROOT_DIR / "frontend" / "dist"
if _DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=str(_DIST_DIR), html=True), name="frontend")
