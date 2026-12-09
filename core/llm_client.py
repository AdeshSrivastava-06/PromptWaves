"""Unified LLM client with Groq primary, Gemini fallback, SQLite cache, and JSON validation."""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, Literal, TypeVar

from google import genai
from google.genai import types as genai_types
from groq import Groq
from pydantic import BaseModel, ValidationError

from core.config import (
    GEMINI_API_KEY,
    GEMINI_LARGE_MODEL,
    GEMINI_SMALL_MODEL,
    GROQ_API_KEY,
    GROQ_LARGE_MODEL,
    GROQ_SMALL_MODEL,
)
from core.db import get_conn, utc_now_iso

T = TypeVar("T", bound=BaseModel)

_LAST_CALL_TS: dict[str, float] = {}
_MIN_INTERVAL_SEC = {"groq": 0.6, "gemini": 0.8}


def _throttle(provider: str, est_tokens: int) -> None:
    now = time.time()
    last = _LAST_CALL_TS.get(provider, 0.0)
    extra = min(2.0, est_tokens / 12000.0)
    wait = _MIN_INTERVAL_SEC.get(provider, 0.5) + extra - (now - last)
    if wait > 0:
        time.sleep(wait)
    _LAST_CALL_TS[provider] = time.time()


def _cache_key(model_tag: str, system: str, prompt: str) -> str:
    raw = f"{model_tag}||{system}||{prompt}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _extract_json_str(raw: str) -> str:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def _log_call(
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cached: bool,
    status: str,
    error_message: str = "",
) -> None:
    try:
        with get_conn() as conn:
            conn.execute(
                """
                INSERT INTO llm_logs (
                    provider, model, prompt_tokens, completion_tokens,
                    cached, status, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    provider,
                    model,
                    prompt_tokens,
                    completion_tokens,
                    1 if cached else 0,
                    status,
                    error_message[:400],
                    utc_now_iso(),
                ),
            )
    except Exception:
        pass


def _call_groq(model: str, system: str, prompt: str, json_mode: bool) -> tuple[str, int, int]:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not configured")
    client = Groq(api_key=GROQ_API_KEY)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.0,
        "max_tokens": 1400,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    resp = client.chat.completions.create(**kwargs)
    text = resp.choices[0].message.content or ""
    usage = getattr(resp, "usage", None)
    p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
    c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
    return text, p_tok, c_tok


def _call_gemini(model: str, system: str, prompt: str, json_mode: bool) -> tuple[str, int, int]:
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    client = genai.Client(api_key=GEMINI_API_KEY)
    cfg_kwargs: dict[str, Any] = {"temperature": 0.0}
    if system:
        cfg_kwargs["system_instruction"] = system
    if json_mode:
        cfg_kwargs["response_mime_type"] = "application/json"

    resp = client.models.generate_content(
        model=model,
        contents=prompt,
        config=genai_types.GenerateContentConfig(**cfg_kwargs),
    )
    text = getattr(resp, "text", "") or ""
    meta = getattr(resp, "usage_metadata", None)
    p_tok = int(getattr(meta, "prompt_token_count", 0) or 0)
    c_tok = int(getattr(meta, "candidates_token_count", 0) or 0)
    return text, p_tok, c_tok


def call_llm(
    prompt: str,
    *,
    system: str = "",
    tier: Literal["small", "large"] = "small",
    response_model: type[T] | None = None,
    use_cache: bool = True,
) -> T | str:
    """Call LLM with persistent SQLite cache, retries, and Groq->Gemini fallback."""
    chain = (
        [
            ("groq", GROQ_SMALL_MODEL),
            ("gemini", GEMINI_SMALL_MODEL),
            ("gemini", GEMINI_LARGE_MODEL),
        ]
        if tier == "small"
        else [
            ("groq", GROQ_LARGE_MODEL),
            ("gemini", GEMINI_LARGE_MODEL),
        ]
    )

    c_key = _cache_key(chain[0][1], system, prompt)
    if use_cache:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT provider, model, response_text, prompt_tokens, completion_tokens FROM llm_cache WHERE cache_key = ?",
                (c_key,),
            ).fetchone()
        if row:
            _log_call(
                row["provider"],
                row["model"],
                row["prompt_tokens"],
                row["completion_tokens"],
                True,
                "ok",
            )
            if response_model is not None:
                return response_model.model_validate_json(_extract_json_str(row["response_text"]))
            return row["response_text"]

    json_mode = response_model is not None
    est_tokens = max(100, (len(system) + len(prompt)) // 4)
    last_error = ""

    for provider, model in chain:
        for attempt in range(2):
            try:
                _throttle(provider, est_tokens)
                if provider == "groq":
                    raw, p_tok, c_tok = _call_groq(model, system, prompt, json_mode)
                else:
                    raw, p_tok, c_tok = _call_gemini(model, system, prompt, json_mode)

                if response_model is not None:
                    parsed = response_model.model_validate_json(_extract_json_str(raw))
                    final_text = parsed.model_dump_json()
                else:
                    parsed = raw
                    final_text = raw

                if use_cache:
                    with get_conn() as conn:
                        conn.execute(
                            """
                            INSERT OR REPLACE INTO llm_cache (
                                cache_key, provider, model, response_text,
                                prompt_tokens, completion_tokens, created_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (c_key, provider, model, final_text, p_tok, c_tok, utc_now_iso()),
                        )
                _log_call(provider, model, p_tok, c_tok, False, "ok")
                return parsed
            except (ValidationError, json.JSONDecodeError) as exc:
                last_error = f"{provider}/{model} JSON validation: {exc}"
                _log_call(provider, model, 0, 0, False, "validation_error", last_error)
            except Exception as exc:
                last_error = f"{provider}/{model}: {exc}"
                _log_call(provider, model, 0, 0, False, "error", last_error)
                time.sleep(1.5 * (attempt + 1))

    raise RuntimeError(f"All LLM providers failed. Last error: {last_error}")
