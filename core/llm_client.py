"""Provider-aware LLM calls with live model validation, retries, and fallback."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
from typing import Any, Literal, TypeVar, overload

import requests
from google import genai
from google.genai import types as genai_types
from groq import Groq
from pydantic import BaseModel, ValidationError

from core.config import (
    GEMINI_API_KEY,
    GROQ_API_KEY,
    MODEL_CONFIG,
)
from core.db import get_conn, utc_now_iso

T = TypeVar("T", bound=BaseModel)
logger = logging.getLogger(__name__)

_LAST_CALL_TS: dict[str, float] = {}
_MIN_INTERVAL_SEC = {"groq": 0.6, "gemini": 0.8}
_MODELS = {provider: {tier: config[tier] for tier in ("small", "large")} for provider, config in MODEL_CONFIG.items()}
_MODEL_CATALOG_READY = False
_MODEL_CATALOG_LOCK = threading.Lock()
_MAX_ATTEMPTS = 2
_RETRYABLE_STATUS_CODES = {404, 429, 503}


class EmptyLLMOutput(RuntimeError):
    """Raised when a provider returns no usable text."""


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
    if not text:
        raise EmptyLLMOutput("Provider returned empty output")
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
                (provider, model, prompt_tokens, completion_tokens, int(cached), status, error_message[:400], utc_now_iso()),
            )
    except sqlite3.Error:
        logger.debug("Unable to persist LLM call log", exc_info=True)


def _fetch_groq_models() -> list[str]:
    if not GROQ_API_KEY:
        return []
    response = requests.get(
        "https://api.groq.com/openai/v1/models",
        headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
        timeout=8,
    )
    response.raise_for_status()
    return sorted(
        item["id"]
        for item in response.json().get("data", [])
        if item.get("active", True)
        and item.get("id")
        and "text" in item.get("input_modalities", ["text"])
        and "text" in item.get("output_modalities", ["text"])
    )


def _fetch_gemini_models() -> list[str]:
    if not GEMINI_API_KEY:
        return []
    page_token = ""
    models: list[str] = []
    while True:
        params: dict[str, Any] = {"pageSize": 100}
        if page_token:
            params["pageToken"] = page_token
        response = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params=params,
            headers={"x-goog-api-key": GEMINI_API_KEY},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        models.extend(
            item["name"].removeprefix("models/")
            for item in payload.get("models", [])
            if "generateContent" in item.get("supportedGenerationMethods", []) and item.get("name")
        )
        page_token = payload.get("nextPageToken", "")
        if not page_token:
            return sorted(set(models))


def _provider_models(provider: str) -> list[str]:
    return _fetch_groq_models() if provider == "groq" else _fetch_gemini_models()


def _resolve_provider_models(provider: str, available: list[str]) -> None:
    for tier in ("small", "large"):
        configured = MODEL_CONFIG[provider][tier]
        if configured in available:
            _MODELS[provider][tier] = configured
            continue
        replacement = next(
            (candidate for candidate in MODEL_CONFIG[provider][f"{tier}_replacements"] if candidate in available),
            available[0],
        )
        _MODELS[provider][tier] = replacement
        logger.warning("Configured %s %s model %s is unavailable; using %s", provider, tier, configured, replacement)


def initialize_model_catalog(*, force: bool = False) -> dict[str, dict[str, str]]:
    """Validate configured model IDs against both API-key-specific live catalogs."""
    global _MODEL_CATALOG_READY
    with _MODEL_CATALOG_LOCK:
        if _MODEL_CATALOG_READY and not force:
            return {provider: models.copy() for provider, models in _MODELS.items()}
        for provider in ("groq", "gemini"):
            if not (GROQ_API_KEY if provider == "groq" else GEMINI_API_KEY):
                continue
            try:
                available = _provider_models(provider)
                logger.info("%s models available to configured key (%d): %s", provider, len(available), ", ".join(available))
                if not available:
                    continue
                _resolve_provider_models(provider, available)
            except (requests.RequestException, ValueError, KeyError, RuntimeError) as exc:
                logger.warning("Could not validate %s model catalog; retaining configured models: %s", provider, exc)
        _MODEL_CATALOG_READY = True
        return {provider: models.copy() for provider, models in _MODELS.items()}


def _call_groq(model: str, system: str, prompt: str, json_mode: bool) -> tuple[str, int, int]:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not configured")
    client = Groq(api_key=GROQ_API_KEY)
    messages = ([{"role": "system", "content": system}] if system else [])
    messages.append({"role": "user", "content": prompt})
    kwargs: dict[str, Any] = {"model": model, "messages": messages, "temperature": 0.0, "max_tokens": 4096}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    try:
        resp = client.chat.completions.create(**kwargs)
    except Exception as exc:
        if json_mode and "json_validate_failed" in str(exc):
            kwargs.pop("response_format", None)
            resp = client.chat.completions.create(**kwargs)
        else:
            raise
    text = resp.choices[0].message.content or ""
    usage = getattr(resp, "usage", None)
    return text, int(getattr(usage, "prompt_tokens", 0) or 0), int(getattr(usage, "completion_tokens", 0) or 0)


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
    return text, int(getattr(meta, "prompt_token_count", 0) or 0), int(getattr(meta, "candidates_token_count", 0) or 0)


def _status_code(exc: Exception) -> int | None:
    resp = getattr(exc, "response", None)
    code = getattr(exc, "status_code", getattr(exc, "code", None))
    if code is None and resp is not None:
        code = getattr(resp, "status_code", None)
    try:
        return int(code) if code is not None else None
    except (TypeError, ValueError):
        return None


def _provider_order(tier: str, preferred_provider: str | None = None) -> list[tuple[str, str]]:
    initialize_model_catalog()
    primary = preferred_provider or ("groq" if GROQ_API_KEY else "gemini")
    fallback = "gemini" if primary == "groq" else "groq"
    providers = [p for p in (primary, fallback) if (GROQ_API_KEY if p == "groq" else GEMINI_API_KEY)]
    return [(provider, _MODELS[provider][tier]) for provider in providers]


def llm_health() -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    try:
        with get_conn() as conn:
            for provider in ("groq", "gemini"):
                success = conn.execute(
                    "SELECT created_at FROM llm_logs WHERE provider=? AND status='ok' ORDER BY id DESC LIMIT 1", (provider,)
                ).fetchone()
                error = conn.execute(
                    "SELECT error_message FROM llm_logs WHERE provider=? AND status!='ok' AND error_message!='' ORDER BY id DESC LIMIT 1", (provider,)
                ).fetchone()
                result[provider] = {
                    "configured": bool(GROQ_API_KEY if provider == "groq" else GEMINI_API_KEY),
                    "models": _MODELS[provider].copy(),
                    "last_success": success["created_at"] if success else None,
                    "last_error": error["error_message"] if error else None,
                }
    except sqlite3.Error:
        for provider in ("groq", "gemini"):
            result[provider] = {
                "configured": bool(GROQ_API_KEY if provider == "groq" else GEMINI_API_KEY),
                "models": _MODELS[provider].copy(), "last_success": None, "last_error": None,
            }
    return result


def _read_llm_cache(c_key: str, response_model: type[T] | None) -> T | str | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT provider, model, response_text, prompt_tokens, completion_tokens FROM llm_cache WHERE cache_key = ?",
            (c_key,),
        ).fetchone()
    if not row:
        return None
    _log_call(row["provider"], row["model"], row["prompt_tokens"], row["completion_tokens"], True, "ok")
    if response_model is not None:
        return response_model.model_validate_json(_extract_json_str(row["response_text"]))
    return str(row["response_text"])


def _write_llm_cache(c_key: str, provider: str, model: str, final_text: str, p_tok: int, c_tok: int) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO llm_cache (cache_key, provider, model, response_text, prompt_tokens, completion_tokens, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (c_key, provider, model, final_text, p_tok, c_tok, utc_now_iso()),
        )


@overload
def call_llm(
    prompt: str,
    *,
    system: str = "",
    tier: Literal["small", "large"] = "small",
    response_model: type[T],
    use_cache: bool = True,
    preferred_provider: Literal["groq", "gemini"] | None = None,
) -> T: ...


@overload
def call_llm(
    prompt: str,
    *,
    system: str = "",
    tier: Literal["small", "large"] = "small",
    response_model: None = None,
    use_cache: bool = True,
    preferred_provider: Literal["groq", "gemini"] | None = None,
) -> str: ...


def call_llm(
    prompt: str,
    *,
    system: str = "",
    tier: Literal["small", "large"] = "small",
    response_model: type[T] | None = None,
    use_cache: bool = True,
    preferred_provider: Literal["groq", "gemini"] | None = None,
) -> T | str:
    """Call the preferred provider, retry transient/invalid responses, then use its counterpart."""
    chain = _provider_order(tier, preferred_provider)
    if not chain:
        raise RuntimeError("No LLM API keys configured")
    c_key = _cache_key(chain[0][1], system, prompt)
    if use_cache:
        cached = _read_llm_cache(c_key, response_model)
        if cached is not None:
            return cached

    json_mode = response_model is not None
    est_tokens = max(100, (len(system) + len(prompt)) // 4)
    last_error = ""
    for provider, model in chain:
        for attempt in range(_MAX_ATTEMPTS):
            try:
                _throttle(provider, est_tokens)
                raw, p_tok, c_tok = (
                    _call_groq(model, system, prompt, json_mode)
                    if provider == "groq"
                    else _call_gemini(model, system, prompt, json_mode)
                )
                if not raw or not raw.strip():
                    raise EmptyLLMOutput("Provider returned empty output")
                parsed: T | str = response_model.model_validate_json(_extract_json_str(raw)) if response_model else raw
                final_text = parsed.model_dump_json() if isinstance(parsed, BaseModel) else parsed
                if use_cache:
                    _write_llm_cache(c_key, provider, model, final_text, p_tok, c_tok)
                _log_call(provider, model, p_tok, c_tok, False, "ok")
                logger.info("LLM call succeeded with %s/%s", provider, model)
                return parsed
            except (RuntimeError, ValueError, OSError, ValidationError, json.JSONDecodeError) as exc:
                last_error = f"{provider}/{model}: {exc}"
                code = _status_code(exc)
                status = "validation_error" if isinstance(exc, (ValidationError, json.JSONDecodeError, EmptyLLMOutput)) else "error"
                _log_call(provider, model, 0, 0, False, status, last_error)
                logger.warning("LLM call failed with %s/%s (attempt %d/%d): %s", provider, model, attempt + 1, _MAX_ATTEMPTS, exc)
                retryable = code is None or code in _RETRYABLE_STATUS_CODES or status == "validation_error"
                if attempt + 1 < _MAX_ATTEMPTS and retryable:
                    time.sleep(0.5 * (2 ** attempt))
                else:
                    break
    raise RuntimeError(f"All LLM providers failed. Last error: {last_error}")
