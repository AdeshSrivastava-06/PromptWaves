"""Unit tests for safety/pipeline.py with mocked LLM classifier."""

from core.db import get_conn, upsert_document, utc_now_iso
from safety import pipeline as safety_mod


def test_evaluate_single_document_quarantines_uncorroborated_shock():
    now = utc_now_iso()
    with get_conn() as conn:
        doc_id, _ = upsert_document(
            conn,
            ticker="INFY.NS",
            source="Random Blog",
            source_type="live_feed",
            url="https://example.com/rumour",
            title="Breaking Shock",
            published_at=now,
            fetched_at=now,
            text="Unconfirmed fraud raid at Infosys office reported by anonymous source.",
            trust_score=0.35,
            safety_status="pending",
        )

    res = safety_mod.evaluate_single_document(doc_id, use_llm=False)
    assert res["status"] == "quarantined"
    assert res["layer"] == "shock_verification"


def test_evaluate_single_document_llm_classifier_verdicts(monkeypatch):
    now = utc_now_iso()
    with get_conn() as conn:
        doc_real, _ = upsert_document(
            conn,
            ticker="ITC.NS",
            source="Mocked News",
            source_type="news",
            url="https://example.com/itc1",
            title="ITC Q3",
            published_at=now,
            fetched_at=now,
            text="ITC FMCG revenue grew steadily in the December quarter.",
            trust_score=0.70,
            safety_status="pending",
        )
        doc_manip, _ = upsert_document(
            conn,
            ticker="ITC.NS",
            source="Mocked News",
            source_type="news",
            url="https://example.com/itc2",
            title="ITC Tip",
            published_at=now,
            fetched_at=now,
            text="ITC will double soon, everyone should load up quietly before close.",
            trust_score=0.70,
            safety_status="pending",
        )

    monkeypatch.setattr(safety_mod, "GROQ_API_KEY", "test-key")

    def fake_classify(title, text, source):
        if "double soon" in text:
            return safety_mod.SafetyClassifierOutput(verdict="manipulative", reason="Promotional hype")
        return safety_mod.SafetyClassifierOutput(verdict="real", reason="Neutral earnings report")

    monkeypatch.setattr(safety_mod, "_classify_with_llm", fake_classify)

    r1 = safety_mod.evaluate_single_document(doc_real, use_llm=True)
    r2 = safety_mod.evaluate_single_document(doc_manip, use_llm=True)
    assert r1["status"] == "trusted"
    assert r1["layer"] == "llm_classifier"
    assert r2["status"] == "quarantined"
    assert r2["layer"] == "llm_classifier"
