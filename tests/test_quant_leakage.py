"""Tests for strict no-leakage causal features and purged walk-forward embargo splits."""

import numpy as np
import pandas as pd

from quant.stack_model import (
    BASE_FEATURES,
    EMBARGO_DAYS,
    HORIZON_DAYS,
    build_cross_sectional_dataset,
    purged_walk_forward_splits,
)


def _synthetic_panel(n_days: int = 320, n_stocks: int = 4) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2023-01-02", periods=n_days)
    rows = []
    for sym in ["^NSEI"] + [f"STK{i}.NS" for i in range(n_stocks)]:
        rets = rng.normal(0.0005, 0.015, size=n_days)
        prices = 100.0 * np.cumprod(1.0 + rets)
        vols = rng.integers(100_000, 1_000_000, size=n_days)
        for dt, p, v in zip(dates, prices, vols):
            rows.append({"ticker": sym, "date": dt, "close": float(p), "volume": float(v)})
    return pd.DataFrame(rows)


def test_causal_features_have_zero_future_leakage():
    panel = _synthetic_panel(n_days=320, n_stocks=4)
    cutoff = pd.Timestamp("2024-02-15")

    ds_full = build_cross_sectional_dataset(panel)
    # Mutate all future prices and volumes strictly after cutoff
    panel_mutated = panel.copy()
    future_mask = panel_mutated["date"] > cutoff
    panel_mutated.loc[future_mask, "close"] *= 5.0
    panel_mutated.loc[future_mask, "volume"] *= 10.0
    ds_mutated = build_cross_sectional_dataset(panel_mutated)

    sub_full = ds_full[ds_full["date"] == cutoff].sort_values("ticker").reset_index(drop=True)
    sub_mut = ds_mutated[ds_mutated["date"] == cutoff].sort_values("ticker").reset_index(drop=True)

    assert not sub_full.empty
    for col in BASE_FEATURES:
        assert np.allclose(sub_full[col].values, sub_mut[col].values, equal_nan=True), f"Leakage in {col}"


def test_purged_walk_forward_splits_enforce_embargo():
    dates = list(pd.bdate_range("2020-01-01", periods=600))
    splits = purged_walk_forward_splits(
        dates, n_splits=5, embargo_days=EMBARGO_DAYS, horizon_days=HORIZON_DAYS
    )
    assert len(splits) >= 3
    date_to_idx = {d: i for i, d in enumerate(dates)}

    for tr_dates, va_dates in splits:
        assert len(tr_dates) >= 80
        assert len(va_dates) > 0
        assert set(tr_dates).isdisjoint(set(va_dates))
        tr_max_idx = max(date_to_idx[d] for d in tr_dates)
        va_min_idx = min(date_to_idx[d] for d in va_dates)
        # Must leave at least horizon_days + embargo_days gap
        assert (va_min_idx - tr_max_idx) >= (HORIZON_DAYS + EMBARGO_DAYS)
