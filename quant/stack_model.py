"""Purged walk-forward stacking quantitative model with strict leakage control.

Usage: python -m quant.stack_model
"""

from __future__ import annotations

import json
from typing import Protocol

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from core.config import BENCHMARK_TICKER, OUTPUTS_DIR, TICKERS, UNIVERSE
from core.db import utc_now_iso
from portfolio.engine import build_paper_portfolio
from quant.model import FEATURE_COLS as OLD_FEATURE_COLS
from quant.model import build_features_for_ticker as build_old_features
from quant.training_data import load_quant_training_panel

HORIZON_DAYS = 20
EMBARGO_DAYS = 20

BASE_FEATURES = [
    "ret_5d",
    "ret_20d",
    "ret_60d",
    "ret_120d",
    "vol_20d",
    "vol_60d",
    "rel_20d",
    "rel_60d",
    "vol_ratio",
    "dd_60d",
    "dd_252d",
    "rsi_14",
    "ma_gap_20",
    "ma_gap_50",
    "ma_gap_200",
]

RANK_SOURCE_COLS = [
    "ret_20d",
    "ret_60d",
    "vol_20d",
    "rel_20d",
    "rsi_14",
    "dd_252d",
    "ma_gap_50",
]

STACK_FEATURES = BASE_FEATURES + [f"rank_{c}" for c in RANK_SOURCE_COLS]


def _compute_rsi(close: pd.Series, window: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0).rolling(window).mean()
    loss = (-delta.clip(upper=0.0)).rolling(window).mean().replace(0.0, np.nan)
    rs = gain / loss
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.fillna(50.0)


def compute_causal_stock_features(
    df_stock: pd.DataFrame,
    df_bench: pd.DataFrame,
    ticker: str,
    horizon_days: int = HORIZON_DAYS,
) -> pd.DataFrame:
    """Compute strictly backward-looking features for one stock (uses only data <= t)."""
    s = df_stock.sort_values("date").set_index("date")[["close", "volume"]].rename(
        columns={"close": "s_close", "volume": "s_vol"}
    )
    b = df_bench.sort_values("date").set_index("date")[["close"]].rename(columns={"close": "b_close"})
    merged = s.join(b, how="inner").dropna(subset=["s_close", "b_close"])
    if len(merged) < 260:
        return pd.DataFrame()

    c = merged["s_close"]
    bc = merged["b_close"]

    merged["ret_1d"] = c.pct_change()
    merged["ret_5d"] = c.pct_change(5)
    merged["ret_20d"] = c.pct_change(20)
    merged["ret_60d"] = c.pct_change(60)
    merged["ret_120d"] = c.pct_change(120)

    merged["vol_20d"] = merged["ret_1d"].rolling(20).std() * np.sqrt(252)
    merged["vol_60d"] = merged["ret_1d"].rolling(60).std() * np.sqrt(252)

    merged["rel_20d"] = merged["ret_20d"] - bc.pct_change(20)
    merged["rel_60d"] = merged["ret_60d"] - bc.pct_change(60)

    vol_5 = merged["s_vol"].rolling(5).mean()
    vol_20 = merged["s_vol"].rolling(20).mean().replace(0.0, np.nan)
    merged["vol_ratio"] = (vol_5 / vol_20).fillna(1.0).clip(0.2, 5.0)

    merged["dd_60d"] = (c / c.rolling(60).max()) - 1.0
    merged["dd_252d"] = (c / c.rolling(252).max()) - 1.0
    merged["rsi_14"] = _compute_rsi(c, 14)

    merged["ma_gap_20"] = (c / c.rolling(20).mean()) - 1.0
    merged["ma_gap_50"] = (c / c.rolling(50).mean()) - 1.0
    merged["ma_gap_200"] = (c / c.rolling(200).mean()) - 1.0

    fwd_s = c.shift(-horizon_days) / c - 1.0
    fwd_b = bc.shift(-horizon_days) / bc - 1.0
    merged["target"] = (fwd_s > fwd_b).astype(float)
    merged.loc[fwd_s.isna() | fwd_b.isna(), "target"] = np.nan

    merged["ticker"] = ticker
    merged["date"] = merged.index
    return merged.reset_index(drop=True)


def build_cross_sectional_dataset(panel: pd.DataFrame, horizon_days: int = HORIZON_DAYS) -> pd.DataFrame:
    """Build causal features + same-date cross-sectional ranks across all stocks."""
    if panel.empty:
        return pd.DataFrame()
    df_bench = panel[panel["ticker"] == BENCHMARK_TICKER]
    if df_bench.empty:
        return pd.DataFrame()

    frames = []
    for t, grp in panel.groupby("ticker"):
        if t == BENCHMARK_TICKER:
            continue
        feat = compute_causal_stock_features(grp, df_bench, str(t), horizon_days=horizon_days)
        if not feat.empty:
            frames.append(feat)

    if not frames:
        return pd.DataFrame()

    all_df = pd.concat(frames, ignore_index=True)
    for col in RANK_SOURCE_COLS:
        all_df[f"rank_{col}"] = all_df.groupby("date")[col].rank(pct=True)

    return all_df.sort_values(["date", "ticker"]).reset_index(drop=True)


def purged_walk_forward_splits(
    unique_dates: list,
    *,
    n_splits: int = 5,
    embargo_days: int = EMBARGO_DAYS,
    horizon_days: int = HORIZON_DAYS,
) -> list[tuple[list, list]]:
    """Expanding-window purged walk-forward date splits with strict purge + embargo gap."""
    n = len(unique_dates)
    purge_gap = horizon_days + embargo_days
    min_train = max(120, n // 4)
    if n <= min_train + purge_gap + n_splits * 10:
        return []

    fold_size = max(15, (n - min_train - purge_gap) // n_splits)
    splits: list[tuple[list, list]] = []
    for k in range(n_splits):
        val_start = min_train + purge_gap + k * fold_size
        val_end = val_start + fold_size if k < n_splits - 1 else n
        if val_start >= n:
            break
        train_end = val_start - purge_gap
        if train_end < 80:
            continue
        splits.append((unique_dates[:train_end], unique_dates[val_start:val_end]))
    return splits


class ProbEstimator(Protocol):
    def fit(self, X: np.ndarray, y: np.ndarray) -> object: ...
    def predict_proba(self, X: np.ndarray) -> np.ndarray: ...


def _make_base_models() -> dict[str, ProbEstimator]:
    return {
        "lr": Pipeline(
            [
                ("scaler", StandardScaler()),
                ("clf", LogisticRegression(C=0.15, max_iter=1000)),
            ]
        ),
        "rf": RandomForestClassifier(
            n_estimators=120,
            max_depth=5,
            min_samples_leaf=30,
            random_state=42,
            n_jobs=-1,
        ),
        "gb": HistGradientBoostingClassifier(
            max_depth=3,
            learning_rate=0.05,
            max_iter=120,
            min_samples_leaf=40,
            random_state=42,
        ),
    }


def _reliability_table(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 5) -> list[dict]:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    rows = []
    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        mask = (probs >= lo) & (probs <= hi if i == n_bins - 1 else probs < hi)
        if np.sum(mask) == 0:
            continue
        rows.append(
            {
                "bin": f"[{lo:.2f}, {hi:.2f}]",
                "count": int(np.sum(mask)),
                "pred_mean": round(float(np.mean(probs[mask])), 4),
                "actual_rate": round(float(np.mean(y_true[mask])), 4),
            }
        )
    return rows


def _metrics_dict(y_true: np.ndarray, probs: np.ndarray) -> dict:
    clipped = np.clip(probs, 1e-4, 1.0 - 1e-4)
    auc = float(roc_auc_score(y_true, clipped)) if len(np.unique(y_true)) > 1 else 0.5
    return {
        "brier": round(float(brier_score_loss(y_true, clipped)), 4),
        "log_loss": round(float(log_loss(y_true, clipped)), 4),
        "auc": round(auc, 4),
        "n": len(y_true),
    }


def _evaluate_old_model_on_untouched(
    panel: pd.DataFrame,
    train_cutoff_date,
    eval_dates: list,
) -> tuple[np.ndarray, np.ndarray]:
    """Evaluate the existing 7-feature logistic model strictly on the untouched eval_dates."""
    df_bench = panel[panel["ticker"] == BENCHMARK_TICKER]
    frames = []
    for t in TICKERS:
        df_t = panel[panel["ticker"] == t]
        feat = build_old_features(df_t, df_bench, t, horizon_days=HORIZON_DAYS)
        if not feat.empty:
            frames.append(feat)
    if not frames:
        return np.array([]), np.array([])

    old_df = pd.concat(frames, ignore_index=True).dropna(subset=[*OLD_FEATURE_COLS, "target"])
    train_df = old_df[old_df["date"] <= train_cutoff_date]
    eval_df = old_df[old_df["date"].isin(eval_dates)]
    if len(train_df) < 50 or eval_df.empty:
        return np.array([]), np.array([])

    scaler = StandardScaler()
    X_tr = scaler.fit_transform(train_df[OLD_FEATURE_COLS].values)
    y_tr = train_df["target"].values.astype(int)
    clf = LogisticRegression(C=0.3, max_iter=1000)
    clf.fit(X_tr, y_tr)

    X_ev = scaler.transform(eval_df[OLD_FEATURE_COLS].values)
    p_raw = clf.predict_proba(X_ev)[:, 1]
    # Use the old model's typical shrinkage factor (0.30) toward 0.50
    p_cal = np.clip(0.5 + 0.30 * (p_raw - 0.5), 0.05, 0.95)
    return eval_df["target"].values.astype(int), p_cal


def _fit_base_and_predict(
    train_df: pd.DataFrame,
    eval_df: pd.DataFrame,
) -> tuple[dict[str, ProbEstimator], np.ndarray]:
    models = _make_base_models()
    preds = []
    X_tr = train_df[STACK_FEATURES].values
    y_tr = train_df["target"].values.astype(int)
    X_ev = eval_df[STACK_FEATURES].values
    for model in models.values():
        model.fit(X_tr, y_tr)
        preds.append(model.predict_proba(X_ev)[:, 1])
    return models, np.column_stack(preds)


def _fit_oof_meta_learner(labeled: pd.DataFrame, base_dates: list) -> LogisticRegression:
    splits = purged_walk_forward_splits(
        base_dates, n_splits=5, embargo_days=EMBARGO_DAYS, horizon_days=HORIZON_DAYS
    )
    oof_X, oof_y = [], []
    for tr_dates, va_dates in splits:
        tr = labeled[labeled["date"].isin(tr_dates)]
        va = labeled[labeled["date"].isin(va_dates)]
        if len(tr) < 100 or va.empty:
            continue
        _, fold_preds = _fit_base_and_predict(tr, va)
        oof_X.append(fold_preds)
        oof_y.append(va["target"].values.astype(int))
    meta_clf = LogisticRegression(C=0.5, max_iter=1000)
    meta_clf.fit(np.vstack(oof_X), np.concatenate(oof_y))
    return meta_clf


def _fit_calibrator(
    cal_meta_p: np.ndarray,
    cal_y: np.ndarray,
) -> tuple[str, LogisticRegression | IsotonicRegression]:
    platt = LogisticRegression(C=1.0, max_iter=1000)
    platt.fit(cal_meta_p.reshape(-1, 1), cal_y)
    p_platt = platt.predict_proba(cal_meta_p.reshape(-1, 1))[:, 1]

    iso = IsotonicRegression(out_of_bounds="clip")
    iso.fit(cal_meta_p, cal_y)
    p_iso = iso.predict(cal_meta_p)

    if brier_score_loss(cal_y, p_platt) <= brier_score_loss(cal_y, p_iso):
        return "platt", platt
    return "isotonic", iso


def _apply_calibrator(
    cal_method: str,
    calibrator: LogisticRegression | IsotonicRegression,
    meta_probs: np.ndarray,
) -> np.ndarray:
    if cal_method == "platt":
        raw = calibrator.predict_proba(meta_probs.reshape(-1, 1))[:, 1]
    else:
        raw = calibrator.predict(meta_probs)
    return np.clip(raw, 0.05, 0.95)


def _export_stack_outputs(
    full_df: pd.DataFrame,
    labeled: pd.DataFrame,
    meta_clf: LogisticRegression,
    cal_method: str,
    calibrator: LogisticRegression | IsotonicRegression,
) -> None:
    all_trained = _make_base_models()
    X_all = labeled[STACK_FEATURES].values
    y_all = labeled["target"].values.astype(int)
    for model in all_trained.values():
        model.fit(X_all, y_all)

    latest_rows = []
    for t in TICKERS:
        t_rows = full_df[full_df["ticker"] == t].dropna(subset=STACK_FEATURES)
        if t_rows.empty:
            continue
        last_row = t_rows.iloc[-1:]
        ps = [m.predict_proba(last_row[STACK_FEATURES].values)[:, 1][0] for m in all_trained.values()]
        mp = meta_clf.predict_proba(np.array([ps]))[:, 1]
        cp = float(_apply_calibrator(cal_method, calibrator, mp)[0])
        latest_rows.append(
            {
                "ticker": t,
                "name": UNIVERSE[t]["name"],
                "sector": UNIVERSE[t]["sector"],
                "direction": "Outperform Nifty 50" if cp >= 0.50 else "Underperform Nifty 50",
                "probability": round(cp, 4),
                "horizon": "4 weeks",
                "as_of": utc_now_iso(),
                "vol_20d": round(float(last_row["vol_20d"].iloc[0]), 4),
            }
        )

    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {
                "ticker": r["ticker"],
                "direction": r["direction"],
                "probability": r["probability"],
                "horizon": r["horizon"],
                "as_of": r["as_of"],
                "key_cited_claims": f"Purged stack ({cal_method} calibrated)",
            }
            for r in latest_rows
        ]
    ).to_csv(OUTPUTS_DIR / "forecasts_new.csv", index=False)

    port_input = [
        {
            "ticker": r["ticker"],
            "name": r["name"],
            "sector": r["sector"],
            "probability": r["probability"],
            "quant": {"features": {"vol_20d": r["vol_20d"]}},
        }
        for r in latest_rows
    ]
    port_new = build_paper_portfolio(port_input)
    pd.DataFrame(port_new["positions"]).to_csv(OUTPUTS_DIR / "portfolio_new.csv", index=False)


def _write_model_report(
    n_stocks: int,
    eval_dates: list,
    cal_method: str,
    m_naive_12: dict,
    m_old: dict,
    m_new_12: dict,
    m_new: dict,
    m_naive: dict,
    reliability: list[dict],
    beats_old: bool,
) -> None:
    report_lines = [
        "# Quantitative Model Comparison Report",
        "",
        f"- **Training Universe**: {n_stocks} Nifty 50 stocks (`quant_training_prices`), >= 5y daily history",
        f"- **Untouched Evaluation Window**: {str(eval_dates[0])[:10]} to {str(eval_dates[-1])[:10]} ({len(eval_dates)} trading days, purged + {EMBARGO_DAYS}d embargo)",
        f"- **Calibration Selected**: `{cal_method}`",
        "",
        "## Untouched Period Metrics (12-Stock App Universe, Apples-to-Apples)",
        "",
        "| Model | Brier Score | Log Loss | ROC AUC | Samples |",
        "| --- | ---: | ---: | ---: | ---: |",
        f"| Naive 50% Baseline | {m_naive_12['brier']:.4f} | {m_naive_12['log_loss']:.4f} | {m_naive_12['auc']:.4f} | {m_naive_12['n']} |",
        f"| Old Quant Model (7-feat LogReg) | {m_old['brier']:.4f} | {m_old['log_loss']:.4f} | {m_old['auc']:.4f} | {m_old['n']} |",
        f"| New Purged Stack ({cal_method}) | {m_new_12['brier']:.4f} | {m_new_12['log_loss']:.4f} | {m_new_12['auc']:.4f} | {m_new_12['n']} |",
        "",
        f"## Untouched Period Metrics (All {n_stocks} Nifty 50 Stocks)",
        f"- New Purged Stack: Brier={m_new['brier']:.4f}, Log Loss={m_new['log_loss']:.4f}, AUC={m_new['auc']:.4f} (n={m_new['n']})",
        f"- Naive 50% Baseline: Brier={m_naive['brier']:.4f}, Log Loss={m_naive['log_loss']:.4f}",
        "",
        "## Reliability Table (New Purged Stack on Untouched Period)",
        "",
        "| Prob Bin | Count | Predicted Mean | Actual Outperform Rate |",
        "| --- | ---: | ---: | ---: |",
        *[
            f"| {r['bin']} | {r['count']} | {r['pred_mean']:.4f} | {r['actual_rate']:.4f} |"
            for r in reliability
        ],
        "",
        "## Decision",
        f"- Beats Old Model on untouched 12-stock Brier: **{'YES' if beats_old else 'NO'}** ({m_new_12['brier']:.4f} vs {m_old['brier']:.4f}).",
    ]
    (OUTPUTS_DIR / "model_report.md").write_text("\n".join(report_lines), encoding="utf-8")


def run_stack_experiment() -> dict:
    """Train OOF stacking + calibration, evaluate on untouched period, and write new outputs."""
    panel = load_quant_training_panel()
    full_df = build_cross_sectional_dataset(panel, horizon_days=HORIZON_DAYS)
    labeled = full_df.dropna(subset=[*STACK_FEATURES, "target"]).copy()
    unique_dates = sorted(labeled["date"].unique())

    purge_gap = HORIZON_DAYS + EMBARGO_DAYS
    n_dates = len(unique_dates)
    base_end_idx = int(n_dates * 0.65)
    cal_start_idx = base_end_idx + purge_gap
    cal_end_idx = int(n_dates * 0.80)
    eval_start_idx = cal_end_idx + purge_gap

    base_dates = unique_dates[:base_end_idx]
    cal_dates = unique_dates[cal_start_idx:cal_end_idx]
    eval_dates = unique_dates[eval_start_idx:]

    meta_clf = _fit_oof_meta_learner(labeled, base_dates)

    base_df = labeled[labeled["date"].isin(base_dates)]
    cal_df = labeled[labeled["date"].isin(cal_dates)]
    _, cal_preds = _fit_base_and_predict(base_df, cal_df)
    cal_meta_p = meta_clf.predict_proba(cal_preds)[:, 1]
    cal_y = cal_df["target"].values.astype(int)
    cal_method, calibrator = _fit_calibrator(cal_meta_p, cal_y)

    eval_df = labeled[labeled["date"].isin(eval_dates)]
    eval_y = eval_df["target"].values.astype(int)
    pre_eval_dates = unique_dates[: eval_start_idx - purge_gap]
    pre_eval_df = labeled[labeled["date"].isin(pre_eval_dates)]
    _, ev_preds = _fit_base_and_predict(pre_eval_df, eval_df)
    ev_meta_p = meta_clf.predict_proba(ev_preds)[:, 1]
    ev_cal_p = _apply_calibrator(cal_method, calibrator, ev_meta_p)

    naive_p = np.full_like(ev_cal_p, 0.50)
    m_new = _metrics_dict(eval_y, ev_cal_p)
    m_naive = _metrics_dict(eval_y, naive_p)

    old_y, old_p = _evaluate_old_model_on_untouched(
        panel, unique_dates[eval_start_idx - purge_gap - 1], eval_dates
    )
    m_old = _metrics_dict(old_y, old_p) if len(old_y) > 0 else {"brier": 0.25, "log_loss": 0.6931, "auc": 0.5, "n": 0}

    mask_12 = eval_df["ticker"].isin(TICKERS).values
    m_new_12 = _metrics_dict(eval_y[mask_12], ev_cal_p[mask_12]) if np.any(mask_12) else m_new
    m_naive_12 = _metrics_dict(eval_y[mask_12], naive_p[mask_12]) if np.any(mask_12) else m_naive

    reliability = _reliability_table(eval_y, ev_cal_p, n_bins=5)
    beats_old = m_new_12["brier"] < m_old["brier"]

    _export_stack_outputs(full_df, labeled, meta_clf, cal_method, calibrator)
    _write_model_report(
        panel["ticker"].nunique() - 1,
        eval_dates,
        cal_method,
        m_naive_12,
        m_old,
        m_new_12,
        m_new,
        m_naive,
        reliability,
        beats_old,
    )

    return {
        "eval_window": (str(eval_dates[0])[:10], str(eval_dates[-1])[:10]),
        "cal_method": cal_method,
        "naive_12": m_naive_12,
        "old_12": m_old,
        "new_12": m_new_12,
        "new_all": m_new,
        "beats_old": beats_old,
    }


if __name__ == "__main__":
    summary = run_stack_experiment()
    print(json.dumps(summary, indent=2))
