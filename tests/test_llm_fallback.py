"""LLM retry and provider fallback tests with mocked provider HTTP results."""

import pytest
from pydantic import BaseModel

import core.llm_client as llm


class Result(BaseModel):
    value: str


class MockHTTPError(RuntimeError):
    def __init__(self, status_code: int):
        super().__init__(f"mock HTTP {status_code}")
        self.status_code = status_code


class MockHTTPResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


@pytest.fixture(autouse=True)
def isolated_client(monkeypatch):
    monkeypatch.setattr(llm, "GROQ_API_KEY", "groq-test-key")
    monkeypatch.setattr(llm, "GEMINI_API_KEY", "gemini-test-key")
    monkeypatch.setattr(llm, "_MODEL_CATALOG_READY", True)
    monkeypatch.setattr(llm, "_MODELS", {
        "groq": {"small": "groq-small", "large": "groq-large"},
        "gemini": {"small": "gemini-small", "large": "gemini-large"},
    })
    monkeypatch.setattr(llm, "_throttle", lambda *_: None)
    monkeypatch.setattr(llm, "_log_call", lambda *_, **__: None)
    monkeypatch.setattr(llm.time, "sleep", lambda *_: None)


def test_catalog_replaces_missing_model_from_mocked_http_lists(monkeypatch):
    monkeypatch.setattr(llm, "_MODEL_CATALOG_READY", False)
    monkeypatch.setattr(llm, "MODEL_CONFIG", {
        "groq": {
            "small": "retired-small", "large": "retired-large",
            "small_replacements": ["groq-replacement"], "large_replacements": ["groq-replacement"],
        },
        "gemini": {
            "small": "gemini-valid", "large": "gemini-valid",
            "small_replacements": ["gemini-valid"], "large_replacements": ["gemini-valid"],
        },
    })
    responses = [
        MockHTTPResponse({"data": [{"id": "groq-replacement", "active": True}]}),
        MockHTTPResponse({"models": [{"name": "models/gemini-valid", "supportedGenerationMethods": ["generateContent"]}]}),
    ]
    calls = []

    def mock_get(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(llm.requests, "get", mock_get)
    selected = llm.initialize_model_catalog(force=True)

    assert selected["groq"] == {"small": "groq-replacement", "large": "groq-replacement"}
    assert selected["gemini"] == {"small": "gemini-valid", "large": "gemini-valid"}
    assert "Authorization" in calls[0][1]["headers"]
    assert calls[1][1]["headers"]["x-goog-api-key"] == "gemini-test-key"


@pytest.mark.parametrize("status_code", [404, 429, 503])
def test_groq_retries_transient_status_then_falls_back_to_gemini(monkeypatch, status_code):
    attempts = {"groq": 0, "gemini": 0}

    def groq(*_):
        attempts["groq"] += 1
        raise MockHTTPError(status_code)

    def gemini(*_):
        attempts["gemini"] += 1
        return '{"value":"gemini response"}', 2, 3

    monkeypatch.setattr(llm, "_call_groq", groq)
    monkeypatch.setattr(llm, "_call_gemini", gemini)

    result = llm.call_llm("prompt", response_model=Result, use_cache=False)

    assert result.value == "gemini response"
    assert attempts == {"groq": 2, "gemini": 1}


def test_gemini_preference_can_fall_back_to_groq(monkeypatch):
    attempts = []

    def groq(*_):
        attempts.append("groq")
        return '{"value":"groq response"}', 1, 1

    def gemini(*_):
        attempts.append("gemini")
        raise MockHTTPError(503)

    monkeypatch.setattr(llm, "_call_groq", groq)
    monkeypatch.setattr(llm, "_call_gemini", gemini)

    result = llm.call_llm("prompt", response_model=Result, use_cache=False, preferred_provider="gemini")

    assert result.value == "groq response"
    assert attempts == ["gemini", "gemini", "groq"]


def test_empty_output_retries_then_uses_fallback(monkeypatch):
    attempts = {"groq": 0, "gemini": 0}

    def groq(*_):
        attempts["groq"] += 1
        return "", 0, 0

    def gemini(*_):
        attempts["gemini"] += 1
        return '{"value":"recovered"}', 1, 1

    monkeypatch.setattr(llm, "_call_groq", groq)
    monkeypatch.setattr(llm, "_call_gemini", gemini)

    assert llm.call_llm("prompt", response_model=Result, use_cache=False).value == "recovered"
    assert attempts == {"groq": 2, "gemini": 1}


def test_invalid_json_retries_once_then_marks_failure(monkeypatch):
    attempts = 0

    def invalid(*_):
        nonlocal attempts
        attempts += 1
        return "not json", 0, 0

    monkeypatch.setattr(llm, "_call_groq", invalid)
    monkeypatch.setattr(llm, "_call_gemini", invalid)

    with pytest.raises(RuntimeError, match="All LLM providers failed"):
        llm.call_llm("prompt", response_model=Result, use_cache=False)
    assert attempts == 4
