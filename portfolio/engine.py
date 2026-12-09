"""Plain-Python paper portfolio construction, backtest, and stress testing."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from core.config import (
    BENCHMARK_TICKER,
    MAX_DRAWDOWN_LIMIT,
    MAX_POSITION_WEIGHT,
    MAX_SECTOR_WEIGHT,
    MIN_CASH_BUFFER,
    OUTPUTS_DIR,
    TICKERS,
    UNIVERSE,
)
from core.db import get_conn
from quant.model import load_price_panel, predict_base_probability


def _enforce_limits(raw_scores: dict[str, float]) -> dict[str, float]:
    """Normalize weights with <=20% stock, <=40% sector, >=10% cash buffer."""
    positive = {t: max(0.0, s) for t, s in raw_scores.items() if s > 0}
    total = sum(positive.values())
    if total <= 0:
        return {t: 0.0 for t in raw_scores}

    max_invested = 1.0 - MIN_CASH_BUFFER
    weights = {t: (positive.get(t, 0.0) / total) * max_invested for t in raw_scores}

    # Iterative cap enforcement
    for _ in range(10):
        for t in list(weights.keys()):
            if weights[t] > MAX_POSITION_WEIGHT:
                weights[t] = MAX_POSITION_WEIGHT

        sector_sums: dict[str, float] = {}
        for t, w in weights.items():
            sec = UNIVERSE[t]["sector"]
            sector_sums[sec] = sector_sums.get(sec, 0.0) + w

        for sec, s_sum in sector_sums.items():
            if s_sum > MAX_SECTOR_WEIGHT and s_sum > 0:
                scale = MAX_SECTOR_WEIGHT / s_sum
                for t in weights:
                    if UNIVERSE[t]["sector"] == sec:
                        weights[t] *= scale

        invested = sum(weights.values())
        if invested <= max_invested + 1e-9:
            break
        scale_all = max_invested / invested
        weights = {t: w * scale_all for t, w in weights.items()}

    return {t: round(w, 4) for t, w in weights.items()}


def build_paper_portfolio(forecasts: list[dict] | None = None) -> dict:
    """Build current paper portfolio from latest forecasts (or quant baseline)."""
    if forecasts is None:
        forecasts = []
        with get_conn() as conn:
            for t in TICKERS:
                row = conn.execute(
                    "SELECT result_json FROM forecasts WHERE ticker = ? ORDER BY id DESC LIMIT 1",
                    (t,),
                ).fetchone()
                if row:
                    forecasts.append(json.loads(row["result_json"]))
                else:
                    q = predict_base_probability(t)
                    forecasts.append(
                        {
                            "ticker": t,
                            "name": UNIVERSE[t]["name"],
                            "sector": UNIVERSE[t]["sector"],
                            "probability": q["base_prob"],
                            "quant": q,
                        }
                    )

    raw_scores: dict[str, float] = {}
    meta_map: dict[str, dict] = {}
    for f in forecasts:
        t = f["ticker"]
        prob = float(f.get("probability", 0.5))
        vol = float(f.get("quant", {}).get("features", {}).get("vol_20d", 0.25) or 0.25)
        edge = max(0.0, prob - 0.50)
        raw_scores[t] = edge / max(vol, 0.12)
        meta_map[t] = {"probability": prob, "vol_20d": vol}

    weights = _enforce_limits(raw_scores)
    cash_weight = round(max(0.0, 1.0 - sum(weights.values())), 4)

    positions = []
    sector_alloc: dict[str, float] = {}
    for t in TICKERS:
        w = weights.get(t, 0.0)
        sec = UNIVERSE[t]["sector"]
        sector_alloc[sec] = round(sector_alloc.get(sec, 0.0) + w, 4)
        positions.append(
            {
                "ticker": t,
                "name": UNIVERSE[t]["name"],
                "sector": sec,
                "probability": meta_map.get(t, {}).get("probability", 0.5),
                "vol_20d": round(meta_map.get(t, {}).get("vol_20d", 0.25), 4),
                "weight": w,
                "weight_pct": round(w * 100, 2),
            }
        )

    positions.sort(key=lambda x: x["weight"], reverse=True)
    backtest = run_portfolio_backtest()
    stress = run_stress_tests(weights)

    return {
        "positions": positions,
        "sector_allocation": sector_alloc,
        "cash_weight": cash_weight,
        "cash_pct": round(cash_weight * 100, 2),
        "backtest": backtest,
        "stress_tests": stress,
    }


def run_portfolio_backtest() -> dict:
    """Backtest position/sector/drawdown-capped paper portfolio on real historical prices."""
    panel = load_price_panel()
    if panel.empty:
        return {"sharpe": 0.0, "max_drawdown": 0.0, "total_return": 0.0, "nifty_return": 0.0, "equity_curve": []}

    piv = panel.pivot_table(index="date", columns="ticker", values="close").sort_index().ffill()
    if BENCHMARK_TICKER not in piv.columns or len(piv) < 120:
        return {"sharpe": 0.0, "max_drawdown": 0.0, "total_return": 0.0, "nifty_return": 0.0, "equity_curve": []}

    rets = piv.pct_change().fillna(0.0)
    stock_cols = [t for t in TICKERS if t in piv.columns]
    if not stock_cols:
        return {"sharpe": 0.0, "max_drawdown": 0.0, "total_return": 0.0, "nifty_return": 0.0, "equity_curve": []}

    # Start after 60-day lookback window
    dates = piv.index[60:]
    port_nav = 1.0
    nifty_nav = 1.0
    peak_nav = 1.0
    current_weights = {t: 0.0 for t in stock_cols}
    curve = []
    daily_port_rets = []

    for i, dt in enumerate(dates):
        if i % 5 == 0:
            # Momentum + relative strength edge signal using only data up to t-1
            hist = piv.loc[:dt].iloc[:-1]
            if len(hist) >= 60:
                r20_s = hist[stock_cols].iloc[-1] / hist[stock_cols].iloc[-21] - 1.0
                r20_b = hist[BENCHMARK_TICKER].iloc[-1] / hist[BENCHMARK_TICKER].iloc[-21] - 1.0
                vol20 = hist[stock_cols].pct_change().tail(20).std() * np.sqrt(252)
                scores = {}
                for t in stock_cols:
                    rel = float(r20_s[t] - r20_b)
                    v = float(vol20[t]) if pd.notna(vol20[t]) and vol20[t] > 0 else 0.25
                    scores[t] = max(0.0, rel) / max(v, 0.12)
                current_weights = _enforce_limits(scores)
                # Max drawdown risk control: halve exposure if drawdown exceeds limit
                dd_now = (port_nav / peak_nav) - 1.0
                if dd_now <= -MAX_DRAWDOWN_LIMIT:
                    current_weights = {t: w * 0.5 for t, w in current_weights.items()}

        day_ret = sum(current_weights.get(t, 0.0) * float(rets.loc[dt, t]) for t in stock_cols)
        nifty_day = float(rets.loc[dt, BENCHMARK_TICKER])
        port_nav *= (1.0 + day_ret)
        nifty_nav *= (1.0 + nifty_day)
        peak_nav = max(peak_nav, port_nav)
        dd = (port_nav / peak_nav) - 1.0
        daily_port_rets.append(day_ret)
        curve.append(
            {
                "date": dt.strftime("%Y-%m-%d"),
                "portfolio_nav": round(port_nav, 4),
                "nifty_nav": round(nifty_nav, 4),
                "drawdown": round(dd, 4),
            }
        )

    arr = np.array(daily_port_rets)
    std = float(np.std(arr))
    sharpe = float((np.mean(arr) * 252) / (std * np.sqrt(252))) if std > 1e-9 else 0.0
    max_dd = float(min(c["drawdown"] for c in curve)) if curve else 0.0

    return {
        "sharpe": round(sharpe, 3),
        "max_drawdown": round(max_dd, 4),
        "total_return": round(port_nav - 1.0, 4),
        "nifty_return": round(nifty_nav - 1.0, 4),
        "equity_curve": curve,
    }


def run_stress_tests(weights: dict[str, float]) -> dict:
    """Run market -10%, sector -15%, and real historical worst-20d replay."""
    panel = load_price_panel()
    if panel.empty:
        return {"market_down_10": 0.0, "worst_sector_down_15": {}, "historical_replay": {}}

    piv = panel.pivot_table(index="date", columns="ticker", values="close").sort_index().ffill()
    rets = piv.pct_change().dropna(how="all")

    # 1. Market down 10% (beta-adjusted)
    mkt_shock = 0.0
    if BENCHMARK_TICKER in rets.columns:
        b_ret = rets[BENCHMARK_TICKER].dropna()
        b_var = float(b_ret.var()) or 1e-6
        for t, w in weights.items():
            if w <= 0 or t not in rets.columns:
                continue
            aligned = pd.concat([rets[t], b_ret], axis=1).dropna()
            beta = float(aligned.iloc[:, 0].cov(aligned.iloc[:, 1]) / b_var) if len(aligned) > 30 else 1.0
            beta = max(0.3, min(2.0, beta))
            mkt_shock += w * (-0.10 * beta)
    else:
        mkt_shock = sum(weights.values()) * -0.10

    # 2. Sector down 15%
    sector_impacts: dict[str, float] = {}
    for t, w in weights.items():
        sec = UNIVERSE[t]["sector"]
        sector_impacts[sec] = round(sector_impacts.get(sec, 0.0) + w * -0.15, 4)

    worst_sec = min(sector_impacts.items(), key=lambda kv: kv[1]) if sector_impacts else ("None", 0.0)

    # 3. Historical worst 20-day Nifty window replay
    hist_replay = {"start": "N/A", "end": "N/A", "nifty_return": 0.0, "portfolio_return": 0.0}
    if BENCHMARK_TICKER in piv.columns and len(piv) > 25:
        roll_20 = piv[BENCHMARK_TICKER].pct_change(20).dropna()
        if not roll_20.empty:
            end_dt = roll_20.idxmin()
            end_pos = piv.index.get_loc(end_dt)
            start_dt = piv.index[max(0, end_pos - 20)]
            nifty_ret = float(piv.loc[end_dt, BENCHMARK_TICKER] / piv.loc[start_dt, BENCHMARK_TICKER] - 1.0)
            port_ret = 0.0
            for t, w in weights.items():
                if w > 0 and t in piv.columns:
                    r_t = float(piv.loc[end_dt, t] / piv.loc[start_dt, t] - 1.0)
                    port_ret += w * r_t
            hist_replay = {
                "start": start_dt.strftime("%Y-%m-%d"),
                "end": end_dt.strftime("%Y-%m-%d"),
                "nifty_return": round(nifty_ret, 4),
                "portfolio_return": round(port_ret, 4),
            }

    return {
        "market_down_10": round(mkt_shock, 4),
        "sector_impacts": sector_impacts,
        "worst_sector": {"sector": worst_sec[0], "impact": worst_sec[1]},
        "historical_replay": hist_replay,
    }


def export_portfolio_outputs(portfolio: dict, out_dir: Path | None = None) -> None:
    target_dir = out_dir or OUTPUTS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    df = pd.DataFrame(portfolio["positions"])
    df.to_csv(target_dir / "portfolio.csv", index=False)

    bt = portfolio["backtest"]
    st = portfolio["stress_tests"]
    rep = st["historical_replay"]
    ws = st["worst_sector"]

    lines = [
        "# Paper Portfolio Stress & Backtest Report",
        "",
        "## Allocation Summary",
        f"- Cash Buffer: {portfolio['cash_pct']:.2f}%",
        f"- Max Stock Limit: {MAX_POSITION_WEIGHT*100:.0f}% | Max Sector Limit: {MAX_SECTOR_WEIGHT*100:.0f}% | Max Drawdown Rule: {MAX_DRAWDOWN_LIMIT*100:.0f}%",
        "",
        "## Real-Price Walk-Forward Backtest",
        f"- Annualized Sharpe Ratio: {bt['sharpe']:.3f}",
        f"- Maximum Drawdown: {bt['max_drawdown']*100:.2f}%",
        f"- Portfolio Total Return: {bt['total_return']*100:.2f}%",
        f"- Nifty 50 Total Return (same window): {bt['nifty_return']*100:.2f}%",
        "",
        "## Stress Tests",
        f"- Market Down 10% (beta-adjusted): {st['market_down_10']*100:.2f}%",
        f"- Worst Sector Down 15% ({ws['sector']}): {ws['impact']*100:.2f}%",
        f"- Historical Drawdown Replay ({rep['start']} to {rep['end']}): Portfolio {rep['portfolio_return']*100:.2f}% vs Nifty 50 {rep['nifty_return']*100:.2f}%",
        "",
        "_Educational paper portfolio only. Not investment advice._",
    ]
    (target_dir / "stress_report.md").write_text("\n".join(lines), encoding="utf-8")
