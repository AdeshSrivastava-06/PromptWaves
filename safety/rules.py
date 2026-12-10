"""Rule-based manipulation, hype, pump, and near-duplicate coordination checks."""

from __future__ import annotations

import re

GUARANTEED_RETURN_RE = re.compile(
    r"\b(?:guaranteed\s+(?:return|profit|gain|multibagger)|100%\s+(?:profit|sure|safe|guaranteed)|"
    r"sure\s*shot|risk[\s\-]?free\s+(?:return|profit)|double\s+your\s+money|zero\s+risk\s+profit)\b",
    re.IGNORECASE,
)

URGENCY_HYPE_RE = re.compile(
    r"\b(?:buy\s+(?:immediately|now|right\s+now|urgently)|last\s+chance|don['\u2019]?t\s+miss|"
    r"upper\s+circuit\s+(?:tomorrow|soon|confirmed)|to\s+the\s+moon|rocket\s+soon|all\s+in\s+now|"
    r"pack\s+your\s+bags|jackpot\s+call)\b",
    re.IGNORECASE,
)

PUMP_PHRASE_RE = re.compile(
    r"\b(?:insider\s+(?:tip|news|info|leaked)|operator\s+(?:game|target|entry)|"
    r"target\s+(?:5x|10x|20x|1000%)|secret\s+multibagger|whatsapp\s+group|telegram\s+channel\s+call)\b",
    re.IGNORECASE,
)

SHOCK_KEYWORDS_RE = re.compile(
    r"\b(?:fraud|raid|raided|sebi\s+ban|resigned|resignation|defaulted|default\s+on|bankruptcy|"
    r"insolvency|delisting|arrested|arrest|rate\s+cut|rate\s+hike|repo\s+rate\s+change|scam|embezzlement)\b",
    re.IGNORECASE,
)


def _shingles(text: str, k: int = 3) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    if len(words) < k:
        return {tuple(words)} if words else set()
    return {tuple(words[i : i + k]) for i in range(len(words) - k + 1)}


def jaccard_similarity(text_a: str, text_b: str) -> float:
    s_a = _shingles(text_a)
    s_b = _shingles(text_b)
    if not s_a or not s_b:
        return 0.0
    return len(s_a & s_b) / len(s_a | s_b)


def check_manipulation_rules(
    text: str,
    *,
    trust_score: float,
    existing_texts: list[str] | None = None,
) -> tuple[bool, list[str]]:
    """Return (is_flagged, reasons)."""
    reasons: list[str] = []
    if GUARANTEED_RETURN_RE.search(text):
        reasons.append("guaranteed_return_language")
    if URGENCY_HYPE_RE.search(text):
        reasons.append("urgency_or_hype_pattern")
    if PUMP_PHRASE_RE.search(text):
        reasons.append("pump_or_insider_tip_phrase")

    if existing_texts and trust_score < 0.70:
        for prev in existing_texts:
            if prev.strip() == text.strip():
                continue
            if jaccard_similarity(text, prev) >= 0.72:
                reasons.append("near_duplicate_coordinated_text")
                break

    return len(reasons) > 0, reasons


def has_shock_claim(text: str) -> bool:
    return bool(SHOCK_KEYWORDS_RE.search(text or ""))
