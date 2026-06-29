"""Groq LLM client wrapper."""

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
health = get_health_tracker()

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"

MAX_RETRIES = 5
INITIAL_BACKOFF_SEC = 2.0


class GroqClientError(Exception):
    """Raised when Groq API call fails."""


class GroqClient:
    def __init__(self, api_key: str | None = None) -> None:
        # Use provided API key or fall back to the default from settings
        if api_key:
            self.api_key = api_key
        else:
            settings = get_settings()
            self.api_key = settings["groq_api_key"]
        self.model = get_settings()["groq_model"]

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        if not self.api_key:
            raise GroqClientError("GROQ_API_KEY is not set")

        # Health and cooldown checks are now handled by ProviderManager, so we proceed directly

        # **RATE LIMITING**: Acquire permission before making request
        limiter = get_rate_limiter("Groq", requests_per_minute=30.0)  # Groq free: 30 RPM
        try:
            limiter.acquire(blocking=True, timeout=300)
        except TimeoutError as e:
            logger.error("Groq rate limiter timeout: %s", e)
            health.record_failure("Groq", "Rate limiter timeout", is_permanent=True)
            raise GroqClientError(f"Rate limiter timeout: {e}") from e

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        last_exc: Exception | None = None
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                response = requests.post(
                    GROQ_API_URL,
                    headers=headers,
                    json=payload,
                    timeout=60,
                )

                # Log response BEFORE raise_for_status()
                if response.status_code >= 400:
                    error_body = response.text
                    try:
                        error_json = response.json()
                        error_msg = error_json.get("error", {}).get("message", error_body)
                    except:
                        error_msg = error_body

                    status = response.status_code
                    logger.error(
                        "[Groq] HTTP %d | Attempt %d/%d | Error: %s",
                        status,
                        attempt,
                        MAX_RETRIES,
                        error_msg[:200],
                    )

                response.raise_for_status()
                data = response.json()
                health.record_success("Groq")
                health.record_fallback_used("Groq")
                return data["choices"][0]["message"]["content"]

            except requests.RequestException as exc:
                last_exc = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)

                # **DETECT PERMANENT ERRORS**
                if status in (401, 403):
                    reason = "Invalid or expired API key"
                    logger.error("[Groq] PERMANENT ERROR: %s (status=%d)", reason, status)
                    health.record_failure("Groq", reason, is_permanent=True)
                    raise GroqClientError(f"Groq permanent error: {reason}") from exc

                elif status == 429:
                    error_msg = ""
                    if hasattr(exc, "response") and exc.response is not None:
                        try:
                            error_json = exc.response.json()
                            error_msg = error_json.get("error", {}).get("message", "")
                        except:
                            error_msg = exc.response.text[:200]

                    # Detect quota errors
                    if "quota" in error_msg.lower() or "limit" in error_msg.lower():
                        reason = f"Quota/Rate limit: {error_msg[:100]}"
                        logger.error(
                            "[Groq] PERMANENT 429: %s — skipping retries",
                            reason,
                        )
                        health.record_failure("Groq", reason, is_permanent=True)
                        raise GroqClientError(f"Groq quota exceeded: {error_msg}") from exc

                    # Regular rate limit retry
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
                            "[Groq] 429 rate-limited — retry %d/%d in %.1fs | Reason: %s",
                            attempt,
                            MAX_RETRIES,
                            wait,
                            error_msg[:100] if error_msg else "rate limit",
                        )
                        time.sleep(wait)
                        continue

                # Other errors
                logger.error("Groq API request failed: %s", exc)
                health.record_failure("Groq", str(exc)[:100])
                raise GroqClientError(f"Groq API request failed: {exc}") from exc

            except (KeyError, IndexError) as exc:
                logger.error("Unexpected Groq response format: %s", exc)
                health.record_failure("Groq", f"Response format error: {str(exc)[:50]}")
                raise GroqClientError("Unexpected Groq response format") from exc

        reason = f"Max retries exceeded: {str(last_exc)[:100]}"
        health.record_failure("Groq", reason)
        raise GroqClientError(
            f"Groq API failed after {MAX_RETRIES} retries: {last_exc}"
        ) from last_exc

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
    ) -> dict[str, Any]:
        raw = self.chat(system_prompt, user_prompt, temperature=temperature)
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
            # Attempt to extract the first valid JSON object from the text by
            # finding a balanced-brace region starting at the first '{', while
            # ignoring braces that appear inside JSON strings.
            start = text.find("{")
            if start == -1:
                raise GroqClientError(f"Failed to parse JSON from LLM response: {text[:200]}")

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
                    # Fall through to raise a helpful error below
                    pass

            raise GroqClientError(f"Failed to parse JSON from LLM response: {text[:200]}")
