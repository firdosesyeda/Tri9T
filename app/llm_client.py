"""
LLM-powered test case generation.

Design decisions (see APPROACH.md, "LLM prompt design + structured-output
strategy" for the full writeup):

- The model is instructed to return ONLY a JSON object matching a fixed
  schema (no prose, no markdown fences). We still defensively strip code
  fences before parsing, because "ignore formatting instructions" is a
  well-known failure mode of smaller/free-tier models.
- The raw response is validated against `schemas.TestCaseList` (Pydantic).
  If parsing or validation fails, we do NOT silently drop the problem: we
  send one corrective follow-up turn quoting the validation error and
  asking for a corrected JSON-only response, up to LLM_MAX_RETRIES times.
- If all retries are exhausted, generation is recorded with status="failed"
  and the validation error, rather than either (a) crashing the request with
  a bare 500, or (b) inventing/backfilling fake test cases to make the
  response "look" successful. A failed generation is still visible via the
  retrieval API -- silently losing the fact an attempt was made would be
  worse than surfacing the failure.
"""
from __future__ import annotations

import json
import re

import httpx
from pydantic import ValidationError

from app.config import ANTHROPIC_API_KEY, ANTHROPIC_MODEL, LLM_MAX_RETRIES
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


def generate_test_cases(excerpt: str) -> tuple[TestCaseList, str, str]:
    """Returns (validated TestCaseList, prompt_used, last_raw_response).
    Raises LLMGenerationError if all retries are exhausted."""
    prompt = build_prompt(excerpt)
    messages = [{"role": "user", "content": prompt}]
    last_raw = None
    last_err = None

    for attempt in range(LLM_MAX_RETRIES + 1):
        raw = _call_anthropic(messages)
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
