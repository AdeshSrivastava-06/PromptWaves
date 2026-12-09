"""Streamlit Research Terminal for Promptwaves NSE Research Desk."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from agents.debate import analyze_ticker
from core.config import BENCHMARK_TICKER, RISK_DISCLOSURE, TICKERS, UNIVERSE
from core.db import get_conn, init_db, upsert_document, utc_now_iso
from core.retrieval import index_documents
from data.refresh import ensure_fresh_data, get_snapshot_info, refresh_all, restore_snapshot_if_needed
from portfolio.engine import build_paper_portfolio, export_portfolio_outputs
from quant.model import load_price_panel, run_walk_forward_backtest
from safety.pipeline import evaluate_single_document, run_safety_pipeline

st.set_page_config(
    page_title="Promptwaves NSE Research Desk",
    layout="wide",
    initial_sidebar_state="expanded",
)

restore_snapshot_if_needed()
init_db()


def _render_footer() -> None:
    st.divider()
    st.caption(RISK_DISCLOSURE)


def _load_latest_forecasts() -> dict[str, dict]:
    out: dict[str, dict] = {}
    with get_conn() as conn:
        for t in TICKERS:
            row = conn.execute(
                "SELECT result_json FROM forecasts WHERE ticker = ? ORDER BY id DESC LIMIT 1",
                (t,),
            ).fetchone()
            if row:
                out[t] = json.loads(row["result_json"])
    return out


def _detect_ticker(text: str) -> str | None:
    low = (text or "").lower()
    for t, meta in UNIVERSE.items():
        for alias in meta["aliases"]:
            if alias.lower() in low:
                return t
    return None


def page_overview() -> None:
    st.title("NSE Research Desk")
    st.caption("Educational multi-agent research terminal for Nifty 50 equities (4-week horizon vs Nifty 50).")

    forecasts = _load_latest_forecasts()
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

    table_rows = []
    for t in TICKERS:
        meta = UNIVERSE[t]
        fc = forecasts.get(t)
        pr = price_rows.get(t, {})
        table_rows.append(
            {
                "Ticker": t,
                "Company": meta["name"],
                "Sector": meta["sector"],
                "Close (INR)": round(pr["close"], 2) if pr.get("close") else None,
                "Price Date": pr.get("date", "No data"),
                "Direction": fc["direction"] if fc else "Not analyzed",
                "Prob (%)": round(fc["probability"] * 100, 1) if fc else None,
                "As Of": fc["as_of"][:19] if fc else "N/A",
                "Verified Docs": doc_counts.get(t, 0),
            }
        )

    df = pd.DataFrame(table_rows)
    st.dataframe(df, use_container_width=True, hide_index=True)

    col1, col2 = st.columns([1, 3])
    with col1:
        if st.button("Run Analysis on All 12 Stocks"):
            progress = st.progress(0)
            for idx, t in enumerate(TICKERS):
                ensure_fresh_data(t)
                run_safety_pipeline(use_llm=True, limit=25)
                index_documents(ticker=t)
                analyze_ticker(t, save=True)
                progress.progress((idx + 1) / len(TICKERS))
            st.rerun()
    with col2:
        bt = run_walk_forward_backtest()
        st.caption(
            f"Walk-forward Quant Calibration: Brier={bt['brier_calibrated']:.4f} "
            f"(Baseline 0.50={bt['baseline_brier']:.4f}, n={bt['n_samples']})"
        )

    _render_footer()


def page_company() -> None:
    st.title("Company Research")
    selected = st.selectbox(
        "Select Company",
        TICKERS,
        format_func=lambda t: f"{t} - {UNIVERSE[t]['name']} ({UNIVERSE[t]['sector']})",
    )

    col_btn, col_lang = st.columns([1, 1])
    with col_btn:
        run_now = st.button("Refresh & Analyze Selected Company")
    with col_lang:
        lang = st.radio("Explainer Language", ["English", "Hindi"], horizontal=True)

    if run_now:
        with st.spinner(f"Fetching fresh data and running debate for {selected}..."):
            fresh = ensure_fresh_data(selected)
            run_safety_pipeline(use_llm=True, limit=30)
            index_documents(ticker=selected)
            fc = analyze_ticker(selected, save=True)
            fc["freshness"] = fresh
            st.session_state[f"fc_{selected}"] = fc

    fc = st.session_state.get(f"fc_{selected}")
    if not fc:
        forecasts = _load_latest_forecasts()
        fc = forecasts.get(selected)

    if not fc:
        st.info("No saved forecast for this company yet. Click 'Refresh & Analyze Selected Company' above.")
    else:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Direction (4 Weeks)", fc["direction"])
        c2.metric("Probability", f"{fc['probability']*100:.1f}%")
        c3.metric("Quant Base / Judge Adj", f"{fc['base_probability']*100:.1f}% / {fc['adjustment']*100:+.1f}pp")
        c4.metric("Citation Pass Rate", f"{fc['debate']['overall_citation_pass_rate']*100:.1f}%")

        st.caption(
            f"Price as of {fc.get('data_timestamp', 'N/A')}, source: Yahoo Finance, may be delayed. "
            f"Forecast generated at {fc.get('as_of', 'N/A')[:19]} UTC."
        )

        st.subheader("Plain-Language Summary (First-Time Investor)")
        if lang == "Hindi":
            st.write(fc.get("plain_hindi_summary") or "Hindi summary unavailable.")
        else:
            st.write(fc.get("plain_english_summary") or "Summary unavailable.")

        st.subheader("Investment Thesis")
        st.write(fc.get("thesis", "No thesis available."))

        r_col, w_col = st.columns(2)
        with r_col:
            st.subheader("Key Risks")
            for r in fc.get("risks", []):
                st.write(f"- {r}")
        with w_col:
            st.subheader("What Would Change View")
            for w in fc.get("what_would_change_view", []):
                st.write(f"- {w}")

        st.subheader("Debate Stances & Verified Evidence")
        stances = fc.get("debate", {}).get("stances", {})
        if stances:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Agent": role,
                            "Stance": stances.get(role, ""),
                            "Citations Passed": fc["debate"]["citation_stats"].get(role, {}).get("passed", 0),
                            "Citations Dropped": fc["debate"]["citation_stats"].get(role, {}).get("dropped", 0),
                        }
                        for role in ("Bull", "Bear", "Risk")
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )

        claims = fc.get("cited_claims", [])
        if claims:
            for cl in claims:
                src = cl.get("source") or "Stored Document"
                url = cl.get("url") or ""
                link_md = f"[{src}]({url})" if url else src
                st.markdown(
                    f"- **{cl['claim']}**  \n"
                    f"  Source: {link_md} (`doc_id={cl['doc_id']}`, published `{cl.get('published_at', 'N/A')[:10]}`)  \n"
                    f"  Quote: \"{cl['quote']}\""
                )
        else:
            st.write("No verified cited claims from sources.")

    # Price vs Nifty 50 Chart
    st.subheader(f"{selected} vs Nifty 50 (Rebased to 100)")
    panel = load_price_panel([selected])
    if not panel.empty:
        piv = panel.pivot_table(index="date", columns="ticker", values="close").dropna()
        if selected in piv.columns and BENCHMARK_TICKER in piv.columns and len(piv) > 5:
            rebased = (piv[[selected, BENCHMARK_TICKER]] / piv[[selected, BENCHMARK_TICKER]].iloc[0]) * 100.0
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=rebased.index, y=rebased[selected], name=selected, line=dict(color="#1F4E79", width=2)))
            fig.add_trace(go.Scatter(x=rebased.index, y=rebased[BENCHMARK_TICKER], name="Nifty 50", line=dict(color="#6B7280", width=1.5)))
            fig.update_layout(
                xaxis_title="Date",
                yaxis_title="Rebased Index (Start = 100)",
                height=340,
                margin=dict(l=20, r=20, t=20, b=20),
            )
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.write("No overlapping price data from sources.")
    else:
        st.write("No price data from sources.")

    # Live Add Item to Feed & Re-run
    st.divider()
    st.subheader("Add Item to Live Feed and Re-run")
    with st.form("add_feed_form"):
        item_title = st.text_input("Headline / Title", value="")
        item_source = st.text_input("Source Name", value="Judge Live Input")
        item_text = st.text_area("Article / Post / Document Text", height=110)
        override_ticker = st.selectbox(
            "Affected Company (Auto-detect or select)",
            ["AUTO"] + TICKERS,
        )
        submitted = st.form_submit_button("Scan, Verify & Re-run")

    if submitted:
        if not item_text.strip():
            st.error("Please enter item text.")
        else:
            target = selected if override_ticker == "AUTO" and not _detect_ticker(f"{item_title} {item_text}") else (
                _detect_ticker(f"{item_title} {item_text}") if override_ticker == "AUTO" else override_ticker
            )
            now = utc_now_iso()
            with get_conn() as conn:
                doc_id, _ = upsert_document(
                    conn,
                    ticker=target,
                    source=item_source or "Judge Live Input",
                    source_type="live_feed",
                    url="https://local.feed/live",
                    title=item_title or "Live Feed Item",
                    published_at=now,
                    fetched_at=now,
                    text=item_text,
                    trust_score=0.35,
                    safety_status="pending",
                )
            safety_verdict = evaluate_single_document(doc_id, use_llm=True)
            prev_prob = fc["probability"] if fc else None

            if safety_verdict.get("status") == "trusted":
                index_documents(ticker=target)

            new_fc = analyze_ticker(target, save=True)
            st.session_state[f"fc_{target}"] = new_fc
            delta = (new_fc["probability"] - prev_prob) if prev_prob is not None else 0.0

            st.subheader("Live Re-run Step Trace")
            st.write(f"1. **Safety Verdict**: `{safety_verdict.get('status')}` (layer: `{safety_verdict.get('layer')}`) - {safety_verdict.get('reason')}")
            st.write(f"2. **Evidence Used**: {len(new_fc.get('cited_claims', []))} verified cited claims")
            st.write(
                f"3. **Forecast Change**: {prev_prob*100:.1f}% -> {new_fc['probability']*100:.1f}% ({delta*100:+.1f} pp)"
                if prev_prob is not None
                else f"3. **New Forecast**: {new_fc['probability']*100:.1f}%"
            )
            st.write(f"4. **Why**: {new_fc['thesis']}")

    _render_footer()


def page_portfolio() -> None:
    st.title("Paper Portfolio")
    st.caption("Rule-based paper allocation: max 20% per stock, max 40% per sector, >=10% cash buffer, 12% max drawdown control.")

    port = build_paper_portfolio()
    export_portfolio_outputs(port)
    bt = port["backtest"]
    st_res = port["stress_tests"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Cash Buffer", f"{port['cash_pct']:.1f}%")
    c2.metric("Backtest Sharpe", f"{bt['sharpe']:.3f}")
    c3.metric("Max Drawdown", f"{bt['max_drawdown']*100:.2f}%")
    c4.metric("Total Return vs Nifty", f"{bt['total_return']*100:.1f}% vs {bt['nifty_return']*100:.1f}%")

    st.subheader("Target Weights")
    st.dataframe(pd.DataFrame(port["positions"]), use_container_width=True, hide_index=True)

    st.subheader("Sector Allocation")
    sec_df = pd.DataFrame(
        [{"Sector": k, "Weight (%)": round(v * 100, 2)} for k, v in port["sector_allocation"].items()]
    )
    st.dataframe(sec_df, use_container_width=True, hide_index=True)

    curve = bt.get("equity_curve", [])
    if curve:
        cdf = pd.DataFrame(curve)
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=cdf["date"], y=cdf["portfolio_nav"], name="Paper Portfolio NAV", line=dict(color="#1F4E79", width=2)))
        fig.add_trace(go.Scatter(x=cdf["date"], y=cdf["nifty_nav"], name="Nifty 50 NAV", line=dict(color="#6B7280", width=1.5)))
        fig.update_layout(xaxis_title="Date", yaxis_title="Growth of 1.0 INR", height=320, margin=dict(l=20, r=20, t=20, b=20))
        st.plotly_chart(fig, use_container_width=True)

        fig_dd = go.Figure()
        fig_dd.add_trace(go.Scatter(x=cdf["date"], y=cdf["drawdown"] * 100, name="Drawdown (%)", line=dict(color="#991B1B", width=1.5)))
        fig_dd.update_layout(xaxis_title="Date", yaxis_title="Drawdown (%)", height=240, margin=dict(l=20, r=20, t=20, b=20))
        st.plotly_chart(fig_dd, use_container_width=True)

    st.subheader("Stress Tests")
    rep = st_res["historical_replay"]
    ws = st_res["worst_sector"]
    st.dataframe(
        pd.DataFrame(
            [
                {"Scenario": "Market Down 10% (beta-adjusted)", "Portfolio Impact": f"{st_res['market_down_10']*100:.2f}%"},
                {"Scenario": f"Worst Sector Down 15% ({ws['sector']})", "Portfolio Impact": f"{ws['impact']*100:.2f}%"},
                {
                    "Scenario": f"Historical Drawdown Replay ({rep['start']} to {rep['end']})",
                    "Portfolio Impact": f"{rep['portfolio_return']*100:.2f}% (Nifty: {rep['nifty_return']*100:.2f}%)",
                },
            ]
        ),
        use_container_width=True,
        hide_index=True,
    )
    _render_footer()


def page_quarantine() -> None:
    st.title("Quarantine Log")
    st.caption("Items blocked by prompt-injection, manipulation-rule, shock-corroboration, or classifier layers. Never sent to debate agents.")

    with get_conn() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT ticker, source, source_type, title, layer, reason, quarantined_at FROM quarantine ORDER BY id DESC LIMIT 200"
            ).fetchall()
        ]
    if rows:
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.write("No quarantined items recorded yet.")
    _render_footer()


def page_status() -> None:
    st.title("Data Status")
    snap = get_snapshot_info()
    st.caption(f"Bundled fallback snapshot timestamp: {snap.get('snapshot_at', 'None')}")

    if st.button("Refresh All Live Sources Now"):
        with st.spinner("Refreshing prices, news, and macro releases..."):
            refresh_all()
            run_safety_pipeline(use_llm=True, limit=50)
            index_documents()
        st.success("Refresh complete.")
        st.rerun()

    with get_conn() as conn:
        src_rows = [dict(r) for r in conn.execute("SELECT * FROM source_status ORDER BY source_name")]
        doc_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT source_type, safety_status, COUNT(*) AS count FROM documents GROUP BY source_type, safety_status ORDER BY source_type"
            )
        ]

    st.subheader("Source Health")
    if src_rows:
        st.dataframe(pd.DataFrame(src_rows), use_container_width=True, hide_index=True)
    else:
        st.write("No source status recorded yet.")

    st.subheader("Documents by Type and Safety Status")
    if doc_rows:
        st.dataframe(pd.DataFrame(doc_rows), use_container_width=True, hide_index=True)

    _render_footer()


page = st.sidebar.radio(
    "Navigation",
    ["Overview", "Company Research", "Paper Portfolio", "Quarantine", "Data Status"],
)

if page == "Overview":
    page_overview()
elif page == "Company Research":
    page_company()
elif page == "Paper Portfolio":
    page_portfolio()
elif page == "Quarantine":
    page_quarantine()
else:
    page_status()
