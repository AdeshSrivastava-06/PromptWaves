"""End-to-end demo script: refresh, safety, index, forecast all 12, portfolio, and live add-item.

Usage: python -m scripts.demo
"""

from __future__ import annotations

import pandas as pd

from agents.debate import analyze_ticker
from core.config import OUTPUTS_DIR, TICKERS
from core.db import get_conn, upsert_document, utc_now_iso
from core.retrieval import index_documents
from data.refresh import ensure_fresh_data, restore_snapshot_if_needed
from portfolio.engine import build_paper_portfolio, export_portfolio_outputs
from quant.model import run_walk_forward_backtest
from safety.pipeline import evaluate_single_document, run_safety_pipeline


def export_forecasts_csv(forecasts: list[dict]) -> None:
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for f in forecasts:
        claims = "; ".join(f"{c['claim']} [{c['doc_id']}]" for c in f.get("cited_claims", [])[:3])
        rows.append(
            {
                "ticker": f["ticker"],
                "direction": f["direction"],
                "probability": f["probability"],
                "horizon": f["horizon"],
                "as_of": f["as_of"],
                "key_cited_claims": claims or "Quant baseline only",
            }
        )
    pd.DataFrame(rows).to_csv(OUTPUTS_DIR / "forecasts.csv", index=False)


def main() -> None:
    restore_snapshot_if_needed()
    print("1. Running safety pipeline over pending documents...")
    safety_summary = run_safety_pipeline(use_llm=True, limit=150)
    print("   Safety summary:", safety_summary)

    print("2. Indexing non-quarantined documents in ChromaDB...")
    n_chunks = index_documents()
    print(f"   Indexed {n_chunks} new chunks.")

    print("3. Running walk-forward quant backtest...")
    bt_quant = run_walk_forward_backtest()
    print(f"   Walk-forward Brier: {bt_quant}")

    print("4. Generating forecasts for all 12 stocks...")
    forecasts = []
    for t in TICKERS:
        ensure_fresh_data(t)
        fc = analyze_ticker(t, save=True)
        forecasts.append(fc)
        cit_rate = fc["debate"]["overall_citation_pass_rate"]
        cit_str = f"{cit_rate:.2f}" if cit_rate is not None else "N/A"
        print(
            f"   {t:14s} | {fc['direction']:20s} | p={fc['probability']:.3f} "
            f"(base={fc['base_probability']:.3f}, adj={fc['adjustment']:+.3f}) "
            f"| cit_pass={cit_str}"
        )

    export_forecasts_csv(forecasts)
    print(f"   Saved {OUTPUTS_DIR / 'forecasts.csv'}")

    print("5. Building paper portfolio and stress tests...")
    port = build_paper_portfolio(forecasts)
    export_portfolio_outputs(port)
    print(
        f"   Sharpe={port['backtest']['sharpe']}, "
        f"MaxDD={port['backtest']['max_drawdown']*100:.2f}%, "
        f"Cash={port['cash_pct']:.1f}%"
    )

    print("6. Running live add-item + re-run flow on a real recent news item from DB...")
    with get_conn() as conn:
        row = conn.execute(
            "SELECT ticker, title, source, url, text FROM documents WHERE source_type = 'news' AND ticker != 'MARKET' LIMIT 1"
        ).fetchone()
    if row:
        now = utc_now_iso()
        with get_conn() as conn:
            did, _ = upsert_document(
                conn,
                ticker=row["ticker"],
                source=f"Live Demo ({row['source']})",
                source_type="live_feed",
                url=row["url"],
                title=row["title"],
                published_at=now,
                fetched_at=now,
                text=row["text"][:1000],
                trust_score=0.70,
                safety_status="pending",
            )
        verdict = evaluate_single_document(did, use_llm=True)
        if verdict.get("status") == "trusted":
            index_documents(ticker=row["ticker"])
        rerun_fc = analyze_ticker(row["ticker"], save=True)
        print(f"   Live item verdict for {row['ticker']}: {verdict}")
        print(f"   Re-run forecast: {rerun_fc['direction']} ({rerun_fc['probability']:.3f})")

    print("Demo complete.")


if __name__ == "__main__":
    main()
