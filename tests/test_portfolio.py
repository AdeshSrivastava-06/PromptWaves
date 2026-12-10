"""Tests for paper portfolio limits and stress engine."""

from core.config import (
    MAX_POSITION_WEIGHT,
    MAX_SECTOR_WEIGHT,
    MIN_CASH_BUFFER,
    TICKERS,
    UNIVERSE,
)
from portfolio.engine import _enforce_limits, build_paper_portfolio


def test_portfolio_limits_enforced():
    raw_scores = {t: 1.0 for t in TICKERS}
    # Skew one stock and one sector heavily
    raw_scores["HDFCBANK.NS"] = 50.0
    raw_scores["ICICIBANK.NS"] = 40.0
    raw_scores["SBIN.NS"] = 30.0

    weights = _enforce_limits(raw_scores)
    assert all(w <= MAX_POSITION_WEIGHT + 1e-6 for w in weights.values())
    assert sum(weights.values()) <= (1.0 - MIN_CASH_BUFFER) + 1e-4

    sector_sums: dict[str, float] = {}
    for t, w in weights.items():
        sec = UNIVERSE[t]["sector"]
        sector_sums[sec] = sector_sums.get(sec, 0.0) + w
    assert all(s <= MAX_SECTOR_WEIGHT + 1e-4 for s in sector_sums.values())


def test_build_paper_portfolio_structure():
    port = build_paper_portfolio()
    assert "positions" in port
    assert "cash_weight" in port
    assert port["cash_weight"] >= MIN_CASH_BUFFER - 1e-4
    assert "backtest" in port
    assert "stress_tests" in port
