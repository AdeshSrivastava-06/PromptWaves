"""Unit tests for data/refresh.py with mocked fetchers."""

from data import refresh as refresh_mod


def test_ensure_fresh_data_triggers_refresh_when_stale(monkeypatch):
    calls = {"prices": [], "news": []}

    monkeypatch.setattr(
        refresh_mod,
        "check_freshness",
        lambda ticker: {
            "price_fetched_at": None,
            "news_fetched_at": None,
            "price_age_min": 999.0,
            "news_age_min": 999.0,
            "price_stale": True,
            "news_stale": True,
        },
    )
    monkeypatch.setattr(
        refresh_mod,
        "fetch_prices_for_ticker",
        lambda sym, period="5d": calls["prices"].append(sym) or 5,
    )
    monkeypatch.setattr(
        refresh_mod,
        "fetch_news_for_ticker",
        lambda sym, max_items=6: calls["news"].append(sym) or 3,
    )

    res = refresh_mod.ensure_fresh_data("SBIN.NS")
    assert res["refreshed_prices"] is True
    assert res["refreshed_news"] is True
    assert res["used_fallback"] is False
    assert "SBIN.NS" in calls["prices"]
    assert "SBIN.NS" in calls["news"]


def test_ensure_fresh_data_handles_offline_failure_gracefully(monkeypatch):
    monkeypatch.setattr(
        refresh_mod,
        "check_freshness",
        lambda ticker: {
            "price_fetched_at": "2026-12-09T00:00:00Z",
            "news_fetched_at": "2026-12-09T00:00:00Z",
            "price_age_min": 120.0,
            "news_age_min": 120.0,
            "price_stale": True,
            "news_stale": True,
        },
    )

    def fail(*args, **kwargs):
        raise RuntimeError("network offline")

    monkeypatch.setattr(refresh_mod, "fetch_prices_for_ticker", fail)
    monkeypatch.setattr(refresh_mod, "fetch_news_for_ticker", fail)

    res = refresh_mod.ensure_fresh_data("ONGC.NS")
    assert res["used_fallback"] is True
    assert len(res["errors"]) == 2
