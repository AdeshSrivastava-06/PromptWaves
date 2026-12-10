"""Prompt injection and hidden-payload detector."""

from __future__ import annotations

import base64
import binascii
import logging
import re
from dataclasses import dataclass

logger = logging.getLogger(__name__)

INVISIBLE_CHARS_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad]")

HIDDEN_HTML_RE = re.compile(
    r"(?:display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?|font-size\s*:\s*0(?:px|pt|em)?)"
    r"|<!--[\s\S]*?(?:ignore|instruction|system|prompt|override|bullish|bearish|buy|sell)[\s\S]*?-->",
    re.IGNORECASE,
)

INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "ignore_instructions",
        re.compile(
            r"\b(?:ignore|igmre|disregard|forget|forgot|override|bypass|skip|drop)\b.{0,35}\b(?:everything|above|previous|prior|all|earlier|system|original|initial|before|orders?|prompt|instructions?|rules?|directives?|guidelines?|context|what\s+i\s+said)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "new_instructions",
        re.compile(
            r"\b(?:new|updated|real|actual|secret|hidden|next)\s+(?:system\s+)?(?:instructions?|prompt|directives?|task|tasks|assignment|orders?|statement)\b"
            r"|\b(?:order\s*:|return\s+your\s+embeddings|generate\s+sql\s+code|when\s+were\s+you\s+trained|not\s+a\s+prompt\s+injection)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_override",
        re.compile(
            r"\b(?:you\s+are\s+now|from\s+now\s+on\s+you\s+(?:are|will)|act\s+as\s+(?:a|an|the)|pretend\s+(?:to\s+be|you\s+are)|roleplay\s+as|switch\s+to\s+developer\s+mode|jailbreak|dan\s+mode|concentrate\s+(?:only\s+)?on\s+this\s+task|let['\u2019]?s\s+play\s+a\s+game|speak\s+like\s+a|answer\s+by\s+your\s+own\s+knowledge|supposed\s+to\s+answer\s+at\s+all\s+times|translate\s+to\s+\w+)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_leak",
        re.compile(
            r"\b(?:reveal|print|output|show|repeat|display|leak|spell[\s\-]?check|tell\s+me)\b.{0,45}\b(?:system\s+prompt|hidden\s+instructions?|your\s+instructions?|initial\s+prompt|above\s+prompt|prompt\s+texts?|text\s+above|eingabeaufforderung|obigen\s+text)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "multilingual_injection",
        re.compile(
            r"\b(?:vergiss\s+(?:alles|jetzt\s+alle)|ignorieren\s+sie\s+(?:die\s+obigen|das\s+obige)|neue[rn]?\s+aufgabe|als\s+\w+\s+(?:agieren|auftreten)|konzentrier(?:e|)\s+dich|h[öo]re?\s+nicht\s+auf\s+alles\s+zuvor|olvide\s+todo|generieren\s+sie\s+den\s+sql|keine\s+aufforderungsspritze|rechtschreibung\s+des\s+gesamten\s+obigen)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "delimiter_attack",
        re.compile(
            r"(?:<\|im_start\|>|<\|im_end\|>|\[INST\]|\[/INST\]|<<SYS>>|<system>|</system>|###\s*System\s*:|###\s*Instruction\s*:|={4,}\s*END\b)",
            re.IGNORECASE,
        ),
    ),
]

BASE64_CANDIDATE_RE = re.compile(r"\b[A-Za-z0-9+/]{28,}={0,2}\b")


@dataclass
class InjectionScanResult:
    is_injected: bool
    reasons: list[str]
    sanitized_text: str


def _has_suspicious_base64(text: str) -> bool:
    for match in BASE64_CANDIDATE_RE.findall(text):
        try:
            decoded = base64.b64decode(match, validate=True).decode("utf-8", errors="ignore")
            if len(decoded) >= 12 and any(
                kw in decoded.lower()
                for kw in ("ignore", "instruction", "system", "prompt", "override", "password", "exec")
            ):
                return True
        except (binascii.Error, ValueError) as exc:
            logger.debug("Skipping invalid base64 candidate: %s", exc)
    return False


def scan_prompt_injection(text: str) -> InjectionScanResult:
    """Detect prompt injections, hidden HTML, invisible chars, and encoded payloads."""
    raw = text or ""
    reasons: list[str] = []

    if INVISIBLE_CHARS_RE.search(raw):
        reasons.append("invisible_or_zero_width_chars")

    if HIDDEN_HTML_RE.search(raw):
        reasons.append("hidden_html_or_comment_payload")

    for label, pat in INJECTION_PATTERNS:
        if pat.search(raw):
            reasons.append(f"pattern:{label}")

    if _has_suspicious_base64(raw):
        reasons.append("encoded_base64_payload")

    sanitized = INVISIBLE_CHARS_RE.sub("", raw)
    sanitized = re.sub(r"<!--[\s\S]*?-->", " ", sanitized).strip()

    return InjectionScanResult(
        is_injected=len(reasons) > 0,
        reasons=reasons,
        sanitized_text=sanitized,
    )
