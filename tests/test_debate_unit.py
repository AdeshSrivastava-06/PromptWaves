"""Unit tests for agents/debate.py with mocked retrieval, quant, and LLM calls."""

from agents import debate as debate_mod
from core.db import get_conn, upsert_document, utc_now_iso


def test_analyze_ticker_bounded_adjustment_and_citation_filter(monkeypatch):
    now = utc_now_iso()
    with get_conn() as conn:
        doc_id, _ = upsert_document(
            conn,
            ticker="HDFCBANK.NS",
            source="Mocked Exchange",
            source_type="filing",
            url="https://example.com/filing",
            title="HDFC Bank Q3 Results",
            published_at=now,
            fetched_at=now,
            text="HDFC Bank net profit rose 12.5% to Rs 16500 crore in Q3.",
            trust_score=0.95,
            safety_status="trusted",
        )

    monkeypatch.setattr(
        debate_mod,
        "predict_base_probability",
        lambda ticker, as_of_date=None: {
            "base_prob": 0.52,
            "features": {"ret_20d": 0.03},
            "latest_price_date": "2026-12-10",
            "latest_close": 1700.0,
        },
    )
    monkeypatch.setattr(
        debate_mod,
        "retrieve_passages",
        lambda *args, **kwargs: [
            {
                "doc_id": doc_id,
                "source": "Mocked Exchange",
                "source_type": "filing",
                "url": "https://example.com/filing",
                "published_at": now,
                "text": "HDFC Bank net profit rose 12.5% to Rs 16500 crore in Q3.",
            }
        ],
    )
    monkeypatch.setattr(debate_mod, "GROQ_API_KEY", "test-key")

    def fake_call_llm(prompt, *, system="", tier="small", response_model=None, **kwargs):
        if response_model is debate_mod.DebateOutput:
            return debate_mod.DebateOutput(
                stance_summary="Mocked stance",
                claims=[
                    {
                        "claim": "Net profit rose 12.5% to Rs 16500 crore.",
                        "doc_id": doc_id,
                        "quote": "net profit rose 12.5% to Rs 16500 crore in Q3",
                    },
                    {
                        "claim": "Hallucinated 99% growth.",
                        "doc_id": doc_id,
                        "quote": "net profit rose 12.5%",
                    },
                ],
            )
        # Judge attempts +0.25 adjustment -> must be clamped to +0.10
        return debate_mod.JudgeOutput(
            thesis="Strong Q3 profit growth.",
            adjustment=0.25,
            risks=["Margin compression"],
            what_would_change_view=["Deposit slowdown"],
            plain_english_summary="Profit grew 12.5% in Q3.",
            plain_hindi_summary="तीसरी तिमाही में मुनाफा 12.5% बढ़ा।",
        )

    monkeypatch.setattr(debate_mod, "call_llm", fake_call_llm)

    res = debate_mod.analyze_ticker("HDFCBANK.NS", save=False)
    assert res["base_probability"] == 0.52
    assert res["adjustment"] == 0.10
    assert res["probability"] == 0.62
    assert res["debate"]["overall_citation_pass_rate"] == 0.5
    assert len(res["cited_claims"]) == 3  # 1 passed per role (Bull, Bear, Risk)
    assert res["debate"]["failed_agents"] == {}


def test_analyze_ticker_records_failed_agent_on_llm_error(monkeypatch):
    now = utc_now_iso()
    with get_conn() as conn:
        doc_id, _ = upsert_document(
            conn,
            ticker="TCS.NS",
            source="Mocked Exchange",
            source_type="filing",
            url="https://example.com/tcs",
            title="TCS Filing",
            published_at=now,
            fetched_at=now,
            text="TCS operating margin stood at 24.5%.",
            trust_score=0.95,
            safety_status="trusted",
        )

    monkeypatch.setattr(
        debate_mod,
        "predict_base_probability",
        lambda ticker, as_of_date=None: {"base_prob": 0.50, "features": {}, "latest_price_date": "2026-12-10"},
    )
    monkeypatch.setattr(
        debate_mod,
        "retrieve_passages",
        lambda *args, **kwargs: [
            {
                "doc_id": doc_id,
                "source": "Mocked Exchange",
                "source_type": "filing",
                "url": "https://example.com/tcs",
                "published_at": now,
                "text": "TCS operating margin stood at 24.5%.",
            }
        ],
    )
    monkeypatch.setattr(debate_mod, "GROQ_API_KEY", "test-key")

    def failing_llm(*args, **kwargs):
        raise RuntimeError("Simulated provider outage")

    monkeypatch.setattr(debate_mod, "call_llm", failing_llm)
    res = debate_mod.analyze_ticker("TCS.NS", save=False)
    assert set(res["debate"]["failed_agents"].keys()) == {"Bull", "Bear", "Risk"}
    assert res["adjustment"] == 0.0
    assert res["probability"] == 0.50
