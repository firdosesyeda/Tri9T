"""
LLM-powered test case generation.

Supports two providers, selected via config.LLM_PROVIDER:
  - "openai"    (default) — uses OpenAI Chat Completions API (gpt-4o)
  - "anthropic"           — uses Anthropic Messages API (claude-sonnet-4-6)

Design decisions:
- The model is instructed to return ONLY a JSON object matching a fixed
  schema (no prose, no markdown fences). We still defensively strip code
  fences before parsing.
- The raw response is validated against `schemas.TestCaseList` (Pydantic).
  If parsing or validation fails, we send one corrective follow-up turn
  quoting the validation error, up to LLM_MAX_RETRIES times.
- If all retries are exhausted, generation is recorded with status="failed".
"""
from __future__ import annotations

import json
import re
import time

import httpx
from pydantic import ValidationError

from app.config import (
    LLM_PROVIDER,
    GROQ_API_KEY, GROQ_MODEL,
    OPENAI_API_KEY, OPENAI_MODEL,
    ANTHROPIC_API_KEY, ANTHROPIC_MODEL,
    LLM_MAX_RETRIES,
)
from app.schemas import TestCaseList

SYSTEM_PROMPT = """You are a senior QA engineer for a regulated home medical device \
(a Class II blood-pressure monitor). Given an excerpt of the device's user/service \
manual, produce 3 to 5 concrete, executable QA test case ideas that verify the \
behavior described in that excerpt.

Rules:
- Each test case must be specific and repeatable: concrete inputs, concrete steps, \
a concrete expected result someone could execute without asking clarifying questions.
- Prefer edge cases and safety-relevant behavior (limits, error codes, timing) over \
restating the happy path alone, when the excerpt supports it.
- Do NOT invent numeric thresholds, error codes, or behavior not present or directly \
implied in the excerpt. If the excerpt is too vague for a concrete threshold, write \
the test case around the qualitative behavior instead.
- Respond with ONLY a single JSON object, no markdown fences, no commentary, \
matching exactly this shape:
{"test_cases": [{"title": str, "preconditions": str, "steps": [str, ...], \
"expected_result": str, "severity": "low"|"medium"|"high"|"critical"}]}
"""


class LLMGenerationError(Exception):
    def __init__(self, message: str, last_raw_response: str | None = None):
        super().__init__(message)
        self.last_raw_response = last_raw_response


def build_prompt(excerpt: str) -> str:
    return f"Manual excerpt:\n\"\"\"\n{excerpt}\n\"\"\"\n\nGenerate the JSON now."


def _strip_fences(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```(json)?", "", text).strip()
    text = re.sub(r"```$", "", text).strip()
    return text


# ── Groq ─────────────────────────────────────────────────────────────────────

def _call_groq(messages: list[dict]) -> str:
    if not GROQ_API_KEY:
        raise LLMGenerationError("GROQ_API_KEY is not set in the environment.")
    resp = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": GROQ_MODEL,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + messages,
            "max_tokens": 1500,
            "temperature": 0.2,
        },
        timeout=60.0,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"]


# ── OpenAI ───────────────────────────────────────────────────────────────────

def _call_openai(messages: list[dict]) -> str:
    if not OPENAI_API_KEY:
        raise LLMGenerationError("OPENAI_API_KEY is not set in the environment.")
    for attempt in range(3):
        resp = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {OPENAI_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": OPENAI_MODEL,
                "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + messages,
                "max_tokens": 1500,
                "temperature": 0.2,
            },
            timeout=60.0,
        )
        if resp.status_code == 429:
            wait = int(resp.headers.get("retry-after", 10))
            print(f"  [OpenAI] 429 rate-limited, waiting {wait}s (attempt {attempt+1}/3)...")
            time.sleep(wait)
            continue
        if resp.status_code == 402 or (resp.status_code == 429 and "quota" in resp.text.lower()):
            raise LLMGenerationError(
                "OpenAI quota exhausted. Please check your billing at https://platform.openai.com/usage",
                last_raw_response=resp.text,
            )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]
    raise LLMGenerationError("OpenAI returned 429 Too Many Requests after 3 retries. Try again later.")


# ── Anthropic ─────────────────────────────────────────────────────────────────

def _call_anthropic(messages: list[dict]) -> str:
    if not ANTHROPIC_API_KEY:
        raise LLMGenerationError("ANTHROPIC_API_KEY is not set in the environment.")
    resp = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": ANTHROPIC_API_KEY,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": ANTHROPIC_MODEL,
            "max_tokens": 1500,
            "system": SYSTEM_PROMPT,
            "messages": messages,
        },
        timeout=60.0,
    )
    resp.raise_for_status()
    data = resp.json()
    text_blocks = [b["text"] for b in data.get("content", []) if b.get("type") == "text"]
    return "\n".join(text_blocks)


# ── Dispatcher ────────────────────────────────────────────────────────────────

def _call_llm(messages: list[dict]) -> str:
    if LLM_PROVIDER == "anthropic":
        return _call_anthropic(messages)
    if LLM_PROVIDER == "openai":
        return _call_openai(messages)
    return _call_groq(messages)  # default


# ── Main entry point ──────────────────────────────────────────────────────────

def generate_test_cases(excerpt: str) -> tuple[TestCaseList, str, str]:
    """Returns (validated TestCaseList, prompt_used, last_raw_response).
    Raises LLMGenerationError if all retries are exhausted."""
    prompt = build_prompt(excerpt)
    messages = [{"role": "user", "content": prompt}]
    last_raw = None
    last_err = None

    for attempt in range(LLM_MAX_RETRIES + 1):
        raw = _call_llm(messages)
        last_raw = raw
        cleaned = _strip_fences(raw)
        try:
            parsed = json.loads(cleaned)
            validated = TestCaseList.model_validate(parsed)
            return validated, prompt, raw
        except (json.JSONDecodeError, ValidationError) as e:
            last_err = str(e)
            messages.append({"role": "assistant", "content": raw})
            messages.append({
                "role": "user",
                "content": (
                    "That response was not valid JSON matching the required schema. "
                    f"Validation error: {last_err}\n"
                    "Return ONLY the corrected JSON object, no commentary, no markdown fences."
                ),
            })

    raise LLMGenerationError(
        f"LLM did not return valid structured output after {LLM_MAX_RETRIES + 1} attempts: {last_err}",
        last_raw_response=last_raw,
    )
