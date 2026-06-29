"""OpenAI chat client for POLARIS LLM stages (GPT-4o-mini primary)."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any

import requests

from utils.config import get_settings
from utils.rate_limiter import get_rate_limiter
from utils.provider_health import get_health_tracker

logger = logging.getLogger(__name__)

OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"

MAX_RETRIES = 5
INITIAL_BACKOFF_SEC = 2.0


class OpenAIClientError(Exception):
    """Raised when OpenAI API call fails."""


class OpenAIClient:
    """Structured-output LLM client. Never receives raw external data sources."""

    def __init__(self) -> None:
        settings = get_settings()
        self.api_key = str(settings["openai_api_key"])
        self.model = str(settings["openai_model"])

    def chat(
        self,
        user_prompt: str,
        system_prompt: str = "You are a precise JSON-only assistant.",
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> str:
        if not self.api_key:
            raise OpenAIClientError("OPENAI_API_KEY is not set")

        # Check provider health
        health = get_health_tracker()
        if not health.should_try_provider("OpenAI"):
            reason = f"Provider on cooldown: {health.get_provider('OpenAI').last_failure_reason}"
            logger.warning("[OpenAI] Skipping due to cooldown: %s", reason)
            raise OpenAIClientError(reason)

        # **RATE LIMITING**: Acquire permission before making request
        limiter = get_rate_limiter("OpenAI", requests_per_minute=3.0)
        try:
            limiter.acquire(blocking=True, timeout=300)
        except TimeoutError as e:
            logger.error("OpenAI rate limiter timeout: %s", e)
            health.record_failure("OpenAI", "Rate limiter timeout", is_permanent=True)
            raise OpenAIClientError(f"Rate limiter timeout: {e}") from e

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        last_exc: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = requests.post(
                    OPENAI_API_URL,
                    headers=headers,
                    json=payload,
                    timeout=90,
                )

                # Log response BEFORE raise_for_status() to capture error details
                if response.status_code >= 400:
                    error_body = response.text
                    try:
                        error_json = response.json()
                        error_msg = error_json.get("error", {}).get("message", error_body)
                    except:
                        error_msg = error_body

                    status = response.status_code
                    logger.error(
                        "OpenAI HTTP %d | Attempt %d/%d | Error: %s",
                        status,
                        attempt,
                        MAX_RETRIES,
                        error_msg[:200],
                    )

                response.raise_for_status()
                data = response.json()
                health.record_success("OpenAI")
                return data["choices"][0]["message"]["content"]

            except requests.RequestException as exc:
                last_exc = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)

                # **DETECT PERMANENT ERRORS** — fail fast
                if status in (401, 403):
                    reason = "Invalid or expired API key"
                    logger.error("[OpenAI] PERMANENT ERROR: %s (status=%d)", reason, status)
                    health.record_failure("OpenAI", reason, is_permanent=True)
                    raise OpenAIClientError(f"OpenAI permanent error: {reason}") from exc

                elif status == 429:
                    # Try to extract error message
                    error_msg = ""
                    if hasattr(exc, "response") and exc.response is not None:
                        try:
                            error_json = exc.response.json()
                            error_msg = error_json.get("error", {}).get("message", "")
                        except:
                            error_msg = exc.response.text[:200]

                    # Detect quota-exhausted errors
                    if "quota" in error_msg.lower() or "credit" in error_msg.lower():
                        reason = f"Quota/Credit exhausted: {error_msg[:100]}"
                        logger.error(
                            "[OpenAI] PERMANENT 429: %s — skipping retries", reason
                        )
                        health.record_failure("OpenAI", reason, is_permanent=True)
                        raise OpenAIClientError(f"OpenAI quota exhausted: {error_msg}") from exc

                    # Regular rate limit — retry with backoff
                    if attempt < MAX_RETRIES:
                        retry_after = None
                        if hasattr(exc, "response") and exc.response is not None:
                            retry_after = exc.response.headers.get("Retry-After")
                        wait = (
                            float(retry_after)
                            if retry_after
                            else INITIAL_BACKOFF_SEC * (2 ** (attempt - 1))
                        )
                        logger.warning(
                            "[OpenAI] 429 rate-limited — retry %d/%d in %.1fs | Reason: %s",
                            attempt,
                            MAX_RETRIES,
                            wait,
                            error_msg[:100] if error_msg else "rate limit",
                        )
                        time.sleep(wait)
                        continue

                # Other errors
                logger.error("OpenAI API request failed: %s", exc)
                health.record_failure("OpenAI", str(exc)[:100])
                raise OpenAIClientError(f"OpenAI API request failed: {exc}") from exc

        reason = f"Max retries exceeded: {str(last_exc)[:100]}"
        health.record_failure("OpenAI", reason)
        raise OpenAIClientError(
            f"OpenAI API failed after {MAX_RETRIES} retries: {last_exc}"
        ) from last_exc

    def chat_json(
        self,
        user_prompt: str,
        system_prompt: str = "You are a precise JSON-only assistant. Return valid JSON only.",
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        raw = self.chat(user_prompt, system_prompt=system_prompt, temperature=temperature)
        return self._parse_json(raw)

    @staticmethod
    def _parse_json(text: str) -> dict[str, Any]:
        text = text.strip()
        fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
        if fence_match:
            text = fence_match.group(1).strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            # Robustly extract first balanced JSON object while ignoring braces inside strings
            start = text.find("{")
            if start == -1:
                raise OpenAIClientError(f"Failed to parse JSON: {text[:200]}")

            depth = 0
            in_string = False
            escape = False
            end_idx = None
            for i in range(start, len(text)):
                ch = text[i]
                if escape:
                    escape = False
                    continue
                if ch == "\\":
                    escape = True
                    continue
                if ch == '"':
                    in_string = not in_string
                    continue
                if in_string:
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        end_idx = i + 1
                        break

            if end_idx:
                candidate = text[start:end_idx]
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    pass

            raise OpenAIClientError(f"Failed to parse JSON: {text[:200]}")
