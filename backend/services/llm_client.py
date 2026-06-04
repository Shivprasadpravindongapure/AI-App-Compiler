"""
services/llm_client.py
───────────────────────
Unified LLM client supporting Google Gemini and OpenAI.

Public API
──────────
  call_llm(system_prompt, user_prompt)  → str
      Calls the configured provider and returns the raw text response.
      Never raises — on any failure returns a JSON-encoded error string.

  extract_json(text)  → dict
      Parses LLM output into a Python dict.
      Handles:
        • Raw JSON
        • JSON inside ```json … ``` or ``` … ``` markdown fences
        • JSON embedded anywhere inside surrounding prose
      Never raises — on parse failure returns {"error": ..., "raw": ...}.

Configuration (environment variables)
──────────────────────────────────────
  LLM_PROVIDER     = gemini | openai          (default: gemini)
  GEMINI_API_KEY   = <key>
  OPENAI_API_KEY   = <key>
  MODEL_NAME       = override default model   (optional)
  LLM_TEMPERATURE  = 0.0–1.0                 (default: 0.2)
  LLM_MAX_TOKENS   = integer                  (default: 8192)

LLM instruction policy
───────────────────────
  All system prompts must instruct the model to return ONLY valid JSON —
  no markdown, no explanation, no surrounding text.
  The JSON_ONLY_SUFFIX constant is appended to every system prompt
  automatically to enforce this contract.
"""

from __future__ import annotations

import json
import logging
import os
import re
import textwrap
from typing import Any

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    before_sleep_log,
)

logger = logging.getLogger(__name__)

# ── Environment ───────────────────────────────────────────────────────────────

LLM_PROVIDER: str   = os.getenv("LLM_PROVIDER", "gemini").lower().strip()
GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
MODEL_NAME: str     = os.getenv("MODEL_NAME", "")          # empty → use defaults
LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.2"))
LLM_MAX_TOKENS: int    = int(os.getenv("LLM_MAX_TOKENS", "8192"))

# Default model names (used when MODEL_NAME env var is not set)
_DEFAULT_GEMINI_MODEL: str = "gemini-2.0-flash"
_DEFAULT_OPENAI_MODEL: str = "gpt-4o"

def _active_model() -> str:
    if MODEL_NAME:
        return MODEL_NAME
    return _DEFAULT_GEMINI_MODEL if LLM_PROVIDER == "gemini" else _DEFAULT_OPENAI_MODEL


# ── JSON-only enforcement suffix ──────────────────────────────────────────────
# This is appended to EVERY system prompt automatically.

JSON_ONLY_SUFFIX: str = textwrap.dedent("""

    ──────────────────────────────────────────────────────────────────────────
    OUTPUT FORMAT — MANDATORY:
    • Return ONLY a single, valid JSON object.
    • Do NOT wrap it in markdown code fences (no ```json, no ```).
    • Do NOT add any explanation, commentary, preamble, or trailing text.
    • Do NOT include any text before or after the JSON.
    • If you are unsure about a field value, use an empty string or empty list.
    • Every required field must be present — never omit required keys.
    ──────────────────────────────────────────────────────────────────────────
""").rstrip()


# ── Error envelope ────────────────────────────────────────────────────────────

def _error_dict(reason: str, raw: str = "") -> dict[str, Any]:
    """Return a standardised error dict so callers always get a dict back."""
    return {
        "error": True,
        "reason": reason,
        "raw": raw[:1000] if raw else "",   # cap to avoid bloat
    }


# ═══════════════════════════════════════════════════════════════════════════════
#  Provider implementations
# ═══════════════════════════════════════════════════════════════════════════════

def _call_gemini(system_prompt: str, user_prompt: str) -> str:
    """
    Call Google Gemini API with JSON mime-type enforcement.

    Gemini's `response_mime_type="application/json"` tells the model to
    produce raw JSON without wrapping, reinforcing our system-prompt instruction.
    """
    try:
        import google.generativeai as genai
    except ImportError as exc:
        raise RuntimeError(
            "google-generativeai package is not installed. "
            "Run: pip install google-generativeai"
        ) from exc

    if not GEMINI_API_KEY:
        raise EnvironmentError("GEMINI_API_KEY is not set.")

    genai.configure(api_key=GEMINI_API_KEY)

    generation_config = genai.GenerationConfig(
        temperature=LLM_TEMPERATURE,
        max_output_tokens=LLM_MAX_TOKENS,
        response_mime_type="application/json",  # force JSON output
    )

    model = genai.GenerativeModel(
        model_name=_active_model(),
        system_instruction=system_prompt + JSON_ONLY_SUFFIX,
        generation_config=generation_config,
    )

    logger.debug("Gemini call — model=%s temperature=%.2f", _active_model(), LLM_TEMPERATURE)
    response = model.generate_content(user_prompt)
    return response.text


def _call_openai(system_prompt: str, user_prompt: str) -> str:
    """
    Call OpenAI API in JSON mode.

    `response_format={"type": "json_object"}` ensures the model returns
    a valid JSON object, complementing the system-prompt instruction.
    """
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError(
            "openai package is not installed. Run: pip install openai"
        ) from exc

    if not OPENAI_API_KEY:
        raise EnvironmentError("OPENAI_API_KEY is not set.")

    client = OpenAI(api_key=OPENAI_API_KEY)

    logger.debug("OpenAI call — model=%s temperature=%.2f", _active_model(), LLM_TEMPERATURE)
    response = client.chat.completions.create(
        model=_active_model(),
        temperature=LLM_TEMPERATURE,
        max_tokens=LLM_MAX_TOKENS,
        response_format={"type": "json_object"},   # JSON mode
        messages=[
            {
                "role": "system",
                "content": system_prompt + JSON_ONLY_SUFFIX,
            },
            {
                "role": "user",
                "content": user_prompt,
            },
        ],
    )
    return response.choices[0].message.content or ""


# ═══════════════════════════════════════════════════════════════════════════════
#  Retry-wrapped public call_llm
# ═══════════════════════════════════════════════════════════════════════════════

@retry(
    retry=retry_if_exception_type(Exception),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=15),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=False,          # we catch below and return error string
)
def _call_provider(system_prompt: str, user_prompt: str) -> str:
    """Internal — calls the configured provider with retry/backoff."""
    if LLM_PROVIDER == "gemini":
        return _call_gemini(system_prompt, user_prompt)
    elif LLM_PROVIDER == "openai":
        return _call_openai(system_prompt, user_prompt)
    else:
        raise ValueError(
            f"Unknown LLM_PROVIDER: '{LLM_PROVIDER}'. "
            "Set LLM_PROVIDER to 'gemini' or 'openai'."
        )


async def call_llm(system_prompt: str, user_prompt: str) -> str:
    """
    Call the configured LLM provider and return the raw text response.

    This function is async for compatibility with FastAPI/asyncio callers.
    The underlying SDK calls are synchronous but fast enough for our pipeline.

    Guarantees:
      • Never raises an exception.
      • On any failure, returns a JSON-encoded error string:
          '{"error": true, "reason": "...", "raw": ""}'

    Parameters
    ----------
    system_prompt : str
        Stage-specific instruction.  The JSON_ONLY_SUFFIX is added automatically.
    user_prompt : str
        The actual data / context for this call.

    Returns
    -------
    str
        Raw LLM text.  Pass to extract_json() for parsing.
    """
    logger.info(
        "call_llm — provider=%s model=%s prompt_chars=%d",
        LLM_PROVIDER,
        _active_model(),
        len(system_prompt) + len(user_prompt),
    )

    try:
        text = _call_provider(system_prompt, user_prompt)
        logger.debug("LLM response length: %d chars", len(text or ""))
        return text or ""
    except Exception as exc:
        logger.error("LLM call failed after retries: %s", exc, exc_info=True)
        return json.dumps(_error_dict(str(exc)))


# ═══════════════════════════════════════════════════════════════════════════════
#  JSON extraction / parsing
# ═══════════════════════════════════════════════════════════════════════════════

# Patterns for stripping markdown fences
_FENCE_PATTERNS: list[re.Pattern] = [
    # ```json … ```
    re.compile(r"```json\s*([\s\S]*?)\s*```", re.IGNORECASE),
    # ``` … ```
    re.compile(r"```\s*([\s\S]*?)\s*```"),
    # `{ … }` inline code
    re.compile(r"`(\{[\s\S]*?\})`"),
]

# Greedy JSON object extractor (outermost { … })
_JSON_OBJECT_RE = re.compile(r"\{[\s\S]*\}", re.DOTALL)


def _strip_fences(text: str) -> str:
    """Remove any markdown code fences wrapping the JSON."""
    for pattern in _FENCE_PATTERNS:
        match = pattern.search(text)
        if match:
            candidate = match.group(1).strip()
            # Only use if it looks like JSON
            if candidate.startswith("{") or candidate.startswith("["):
                return candidate
    return text


def _extract_json_object(text: str) -> str:
    """Extract the outermost JSON object from a string."""
    match = _JSON_OBJECT_RE.search(text)
    return match.group(0) if match else text


def extract_json(text: str) -> dict[str, Any]:
    """
    Parse LLM output into a Python dict.

    Strategy (tried in order):
      1. Parse as-is (happy path — model followed instructions)
      2. Strip markdown fences, then parse
      3. Regex-extract the outermost JSON object, then parse
      4. Return a standardised error dict

    Guarantees:
      • Never raises an exception.
      • Always returns a dict (may be an error envelope).

    Parameters
    ----------
    text : str
        Raw LLM response string.

    Returns
    -------
    dict
        Parsed JSON data, or {"error": True, "reason": ..., "raw": ...}
    """
    if not text or not text.strip():
        logger.warning("extract_json called with empty text")
        return _error_dict("LLM returned an empty response.", text)

    raw = text.strip()

    # ── Attempt 1: parse directly ─────────────────────────────────────────────
    try:
        result = json.loads(raw)
        if isinstance(result, dict):
            logger.debug("extract_json: direct parse succeeded")
            return result
        # JSON array — wrap it so callers always get a dict
        logger.warning("extract_json: LLM returned a JSON array, wrapping in dict")
        return {"items": result}
    except json.JSONDecodeError:
        pass

    # ── Attempt 2: strip markdown fences ──────────────────────────────────────
    defenced = _strip_fences(raw)
    if defenced != raw:
        try:
            result = json.loads(defenced)
            if isinstance(result, dict):
                logger.debug("extract_json: fence-stripped parse succeeded")
                return result
        except json.JSONDecodeError:
            pass

    # ── Attempt 3: regex-extract outermost {} ─────────────────────────────────
    extracted = _extract_json_object(defenced if defenced != raw else raw)
    try:
        result = json.loads(extracted)
        if isinstance(result, dict):
            logger.debug("extract_json: regex-extraction parse succeeded")
            return result
    except json.JSONDecodeError:
        pass

    # ── Attempt 4: give up ────────────────────────────────────────────────────
    logger.error(
        "extract_json: all parse strategies failed. Raw (first 300 chars): %s",
        raw[:300],
    )
    return _error_dict(
        "LLM output could not be parsed as JSON after 3 extraction strategies.",
        raw,
    )


async def call_llm_json(system_prompt: str, user_prompt: str) -> dict[str, Any]:
    """
    Convenience wrapper: call_llm + extract_json in one step.

    Returns a dict.  If parsing fails the dict will contain {"error": True, ...}.
    Callers should check for the "error" key before using the result.
    """
    raw = await call_llm(system_prompt, user_prompt)
    return extract_json(raw)


# ═══════════════════════════════════════════════════════════════════════════════
#  Diagnostics helper (used by startup health-check)
# ═══════════════════════════════════════════════════════════════════════════════

def get_llm_info() -> dict[str, str]:
    """Return current LLM configuration (safe to log — no secrets)."""
    return {
        "provider": LLM_PROVIDER,
        "model": _active_model(),
        "temperature": str(LLM_TEMPERATURE),
        "max_tokens": str(LLM_MAX_TOKENS),
        "gemini_key_set": "yes" if GEMINI_API_KEY else "NO",
        "openai_key_set": "yes" if OPENAI_API_KEY else "NO",
    }
