"""Plain-Python walk-forward quantitative model and calibration."""

from __future__ import annotations

import gc
import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from core.config import BENCHMARK_TICKER, TICKERS
from core.db import get_conn, utc_now_iso

FEATURE_COLS = [
    "ret_5d",
    "ret_20d",
    "ret_60d",
    "vol_20d",
    "rel_20d",
    "rel_60d",
    "vol_ratio",
]


def load_price_panel(tickers: list[str] | None = None) -> pd.DataFrame:
    """Load close & volume panel from SQLite."""
    target = [BENCHMARK_TICKER] + (tickers or TICKERS)
    placeholders = ",".join("?" for _ in target)
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT ticker, date, close, volume FROM prices WHERE ticker IN ({placeholders}) ORDER BY date ASC",
            target,
        ).fetchall()
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    df["date"] = pd.to_datetime(df["date"])
    return df


def build_features_for_ticker(
    df_stock: pd.DataFrame,
    df_bench: pd.DataFrame,
    ticker: str,
    horizon_days: int = 20,
) -> pd.DataFrame:
    """Compute backward-looking features and forward 4-week outperformance target."""
    s = df_stock.sort_values("date").set_index("date")[["close", "volume"]].rename(
        columns={"close": "s_close", "volume": "s_vol"}
    )
    b = df_bench.sort_values("date").set_index("date")[["close"]].rename(columns={"close": "b_close"})
    merged = s.join(b, how="inner").dropna(subset=["s_close", "b_close"])
    if len(merged) < 100:
        return pd.DataFrame()

    merged["ret_1d"] = merged["s_close"].pct_change()
    merged["ret_5d"] = merged["s_close"].pct_change(5)
    merged["ret_20d"] = merged["s_close"].pct_change(20)
    merged["ret_60d"] = merged["s_close"].pct_change(60)
    merged["vol_20d"] = merged["ret_1d"].rolling(20).std() * np.sqrt(252)

    b_ret_20d = merged["b_close"].pct_change(20)
    b_ret_60d = merged["b_close"].pct_change(60)
    merged["rel_20d"] = merged["ret_20d"] - b_ret_20d
    merged["rel_60d"] = merged["ret_60d"] - b_ret_60d

    vol_5 = merged["s_vol"].rolling(5).mean()
    vol_20 = merged["s_vol"].rolling(20).mean().replace(0, np.nan)
    merged["vol_ratio"] = (vol_5 / vol_20).fillna(1.0).clip(0.2, 5.0)

    fwd_s = merged["s_close"].shift(-horizon_days) / merged["s_close"] - 1.0
    fwd_b = merged["b_close"].shift(-horizon_days) / merged["b_close"] - 1.0
    merged["target"] = (fwd_s > fwd_b).astype(float)
    merged.loc[fwd_s.isna() | fwd_b.isna(), "target"] = np.nan
    merged["ticker"] = ticker
    merged["date"] = merged.index
    return merged.reset_index(drop=True)


def _build_universe_frames(panel: pd.DataFrame, horizon_days: int) -> list[pd.DataFrame]:
    df_bench = panel[panel["ticker"] == BENCHMARK_TICKER]
    frames = []
    for t in TICKERS:
        feat = build_features_for_ticker(panel[panel["ticker"] == t], df_bench, t, horizon_days=horizon_days)
        if not feat.empty:
            frames.append(feat)
    return frames


def _tune_shrinkage_alpha(p_arr: np.ndarray, y_arr: np.ndarray) -> float:
    split = len(p_arr) // 2
    if split < 30:
        return 1.0
    best_alpha, best_b = 1.0, 999.0
    for a in np.linspace(0.3, 1.0, 15):
        p_cal = 0.5 + a * (p_arr[:split] - 0.5)
        b = float(np.mean((p_cal - y_arr[:split]) ** 2))
        if b < best_b:
            best_b = b
            best_alpha = float(a)
    return best_alpha


def run_walk_forward_backtest(horizon_days: int = 20) -> dict:
    """Walk-forward training, Brier score vs 0.50 baseline, and shrinkage calibration."""
    empty = {"brier_raw": 0.25, "brier_calibrated": 0.25, "baseline_brier": 0.25, "alpha": 1.0, "n_samples": 0}
    with get_conn() as conn:
        sig = conn.execute("SELECT MAX(date) AS max_d, COUNT(*) AS cnt FROM prices").fetchone()
        cache_key = f"wf_bt:v1:{horizon_days}:{sig['max_d'] if sig else ''}:{sig['cnt'] if sig else 0}"
        cached = conn.execute("SELECT response_text FROM llm_cache WHERE cache_key = ?", (cache_key,)).fetchone()
        if cached:
            try:
                return json.loads(cached["response_text"])
            except (json.JSONDecodeError, TypeError):
                pass

    panel = load_price_panel()
    if panel.empty:
        return empty

    frames = _build_universe_frames(panel, horizon_days)
    if not frames:
        return empty

    all_df = pd.concat(frames, ignore_index=True)
    labeled = all_df.dropna(subset=[*FEATURE_COLS, "target"]).sort_values("date").reset_index(drop=True)
    unique_dates = sorted(labeled["date"].unique())
    if len(unique_dates) < 120:
        return empty

    preds: list[float] = []
    actuals: list[float] = []
    min_train_idx = max(80, len(unique_dates) // 3)
    for idx in range(min_train_idx, len(unique_dates), 5):
        cutoff_idx = max(0, idx - horizon_days)
        train_df = labeled[labeled["date"] <= unique_dates[cutoff_idx]]
        test_df = labeled[labeled["date"] == unique_dates[idx]]
        if len(train_df) < 100 or test_df.empty:
            continue
        scaler = StandardScaler()
        clf = LogisticRegression(C=0.3, max_iter=1000)
        clf.fit(scaler.fit_transform(train_df[FEATURE_COLS].values), train_df["target"].values.astype(int))
        p_te = clf.predict_proba(scaler.transform(test_df[FEATURE_COLS].values))[:, 1]
        preds.extend(p_te.tolist())
        actuals.extend(test_df["target"].values.tolist())

    if not preds:
        return empty

    p_arr, y_arr = np.array(preds), np.array(actuals)
    best_alpha = _tune_shrinkage_alpha(p_arr, y_arr)
    p_cal_all = np.clip(0.5 + best_alpha * (p_arr - 0.5), 0.05, 0.95)
    result = {
        "brier_raw": round(float(np.mean((p_arr - y_arr) ** 2)), 4),
        "brier_calibrated": round(float(np.mean((p_cal_all - y_arr) ** 2)), 4),
        "baseline_brier": round(float(np.mean((0.5 - y_arr) ** 2)), 4),
        "alpha": round(best_alpha, 2),
        "n_samples": len(p_arr),
    }
    with get_conn() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO llm_cache (
                cache_key, provider, model, response_text, prompt_tokens, completion_tokens, created_at
            ) VALUES (?, 'quant', 'logreg_v1', ?, 0, 0, ?)
            """,
            (cache_key, json.dumps(result), utc_now_iso()),
        )
    return result


def predict_base_probability(ticker: str, as_of_date: str | None = None, horizon_days: int = 20) -> dict:
    """Predict calibrated 4-week Nifty-outperformance probability using only data <= as_of_date."""
    empty = {"base_prob": 0.5, "features": {}, "latest_price_date": None, "latest_close": None}
    panel = load_price_panel()
    if panel.empty:
        return empty

    if as_of_date:
        panel = panel[panel["date"] <= pd.to_datetime(as_of_date[:10])]

    frames = _build_universe_frames(panel, horizon_days)
    target_feat = next((f for f in frames if str(f["ticker"].iloc[0]) == ticker), None)
    valid_feat = target_feat.dropna(subset=FEATURE_COLS) if target_feat is not None else pd.DataFrame()
    if not frames or valid_feat.empty:
        return empty

    target_latest = valid_feat.iloc[-1]
    train_df = pd.concat(frames, ignore_index=True).dropna(subset=[*FEATURE_COLS, "target"])
    if len(train_df) < 100:
        return empty

    scaler = StandardScaler()
    clf = LogisticRegression(C=0.3, max_iter=1000)
    clf.fit(scaler.fit_transform(train_df[FEATURE_COLS].values), train_df["target"].values.astype(int))
    p_raw = float(clf.predict_proba(scaler.transform(np.array([[float(target_latest[c]) for c in FEATURE_COLS]])))[0, 1])

    bt = run_walk_forward_backtest(horizon_days=horizon_days)
    alpha = bt.get("alpha", 0.75)
    p_cal = float(np.clip(0.5 + alpha * (p_raw - 0.5), 0.10, 0.90))

    out = {
        "base_prob": round(p_cal, 4),
        "raw_prob": round(p_raw, 4),
        "alpha": alpha,
        "brier_calibrated": bt["brier_calibrated"],
        "baseline_brier": bt["baseline_brier"],
        "latest_price_date": target_latest["date"].strftime("%Y-%m-%d"),
        "latest_close": round(float(target_latest["s_close"]), 2),
        "features": {c: round(float(target_latest[c]), 4) for c in FEATURE_COLS},
    }
    del panel, train_df, target_latest, scaler, clf, bt
    gc.collect()
    return out
