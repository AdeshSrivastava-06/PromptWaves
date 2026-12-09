"""Tests for plain-Python citation verifier."""

from core.verifier import verify_claims


def test_verifier_passes_exact_and_numeric_match():
    docs = {
        "doc1": "HDFC Bank reported net profit of Rs 16,511 crore in Q2, up 5.3% year-on-year."
    }
    claims = [
        {
            "claim": "HDFC Bank Q2 net profit rose 5.3% to Rs 16,511 crore.",
            "doc_id": "doc1",
            "quote": "reported net profit of Rs 16,511 crore in Q2, up 5.3% year-on-year",
        }
    ]
    res = verify_claims(claims, doc_lookup=docs)
    assert res["passed"] == 1
    assert res["pass_rate"] == 1.0


def test_verifier_drops_hallucinated_number_and_missing_quote():
    docs = {"doc1": "Infosys revenue grew 3.1% in constant currency."}
    claims = [
        {
            "claim": "Infosys revenue grew 12.5% in constant currency.",
            "doc_id": "doc1",
            "quote": "Infosys revenue grew 3.1% in constant currency.",
        },
        {
            "claim": "Infosys signed a mega deal.",
            "doc_id": "doc1",
            "quote": "mega deal worth 2 billion dollars",
        },
        {
            "claim": "Missing doc claim",
            "doc_id": "unknown_doc",
            "quote": "some quote",
        },
    ]
    res = verify_claims(claims, doc_lookup=docs)
    assert res["passed"] == 0
    assert len(res["dropped"]) == 3
    reasons = {d["drop_reason"] for d in res["dropped"]}
    assert "number_not_in_quote" in reasons
    assert "quote_not_in_document" in reasons
    assert "doc_id_not_found_or_quarantined" in reasons
