import json

import pytest

from app import llm_client


VALID_JSON = json.dumps({
    "test_cases": [
        {
            "title": "E3 triggers within safety window",
            "preconditions": "Cuff fitted to test bladder rated above device max pressure",
            "steps": ["Inflate cuff past the documented over-pressure threshold",
                       "Observe LCD and deflation behavior"],
            "expected_result": "Device displays E3 and reaches safe residual pressure within 2 seconds",
            "severity": "high",
        }
    ]
})

MALFORMED_JSON = "Sure! Here are some test cases:\n```json\n{not valid json"


def test_generate_test_cases_success_path(monkeypatch):
    # Patch the dispatcher so the test is provider-agnostic
    monkeypatch.setattr(llm_client, "_call_llm", lambda messages: VALID_JSON)

    validated, prompt, raw = llm_client.generate_test_cases("some excerpt")
    assert len(validated.test_cases) == 1
    assert validated.test_cases[0].severity == "high"
    assert "some excerpt" in prompt


def test_generate_test_cases_retries_after_malformed_response_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def fake_call(messages):
        calls["n"] += 1
        if calls["n"] == 1:
            return MALFORMED_JSON
        return VALID_JSON

    monkeypatch.setattr(llm_client, "_call_llm", fake_call)
    validated, prompt, raw = llm_client.generate_test_cases("some excerpt")
    assert calls["n"] == 2
    assert len(validated.test_cases) == 1


def test_generate_test_cases_raises_after_exhausting_retries(monkeypatch):
    monkeypatch.setattr(llm_client, "LLM_MAX_RETRIES", 1)
    monkeypatch.setattr(llm_client, "_call_llm", lambda messages: MALFORMED_JSON)

    with pytest.raises(llm_client.LLMGenerationError):
        llm_client.generate_test_cases("some excerpt")


def test_missing_api_key_raises_immediately(monkeypatch):
    # Clear all provider keys so whichever provider is active raises
    monkeypatch.setattr(llm_client, "GROQ_API_KEY", "")
    monkeypatch.setattr(llm_client, "OPENAI_API_KEY", "")
    monkeypatch.setattr(llm_client, "ANTHROPIC_API_KEY", "")
    with pytest.raises(llm_client.LLMGenerationError):
        llm_client.generate_test_cases("some excerpt")
