"""Centralized Provider Manager for Groq API Keys.

This module implements a singleton `ProviderManager` that maintains a pool of Groq
API keys (read from the environment via `utils.config.get_settings`). It selects the
first healthy key, attempts an LLM request, and on failure marks the key as
temporarily unavailable with a cooldown. When all Groq keys are exhausted it
falls back to the OpenAI client (if configured).

The manager is deliberately lightweight – it does **not** embed any business
logic of the pipeline stages. All stages should import
`from utils.provider_manager import ProviderManager` and call
`ProviderManager().request(...)`.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from utils.config import get_settings
import os
from utils.provider_health import get_health_tracker
from utils.llm_client import GroqClient, GroqClientError

logger = logging.getLogger(__name__)


class ProviderInfo:
    """Simple holder for an API key and its cooldown state."""

    def __init__(self, name: str, api_key: str) -> None:
        self.name = name
        self.api_key = api_key
        self.cooldown_until: float = 0.0

    @property
    def healthy(self) -> bool:
        return bool(self.api_key) and (self.cooldown_until <= 0 or self.cooldown_until <= __import__("time").time())

    def mark_cooldown(self, seconds: int) -> None:
        import time

        self.cooldown_until = time.time() + seconds
        logger.warning("[ProviderManager] %s placed on cooldown for %ds", self.name, seconds)


class ProviderManager:
    """Singleton managing a pool of Groq keys with automatic fail‑over.

    Usage example:
        manager = ProviderManager()
        result = manager.request(
            system_prompt="Return JSON.",
            user_prompt=prompt,
            json=True,
        )
    """

    _instance: Optional["ProviderManager"] = None

    def __new__(cls) -> "ProviderManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._init()
        return cls._instance

    def _init(self) -> None:
        self.providers: List[ProviderInfo] = []
        self._load_keys()
        self.health = get_health_tracker()

    def _load_keys(self) -> None:
        """Read Groq keys from environment variables GROQ_API_KEY_1, 2, …"""
        for i in range(1, 20):  # arbitrary upper bound
            env_name = f"GROQ_API_KEY_{i}"
            key = os.getenv(env_name) or os.getenv("GROQ_API_KEY")  # fall back to single key if set
            if not key:
                # stop loading once a missing entry is encountered
                if i == 1:
                    logger.info("[ProviderManager] No Groq keys found in environment.")
                break
            self.providers.append(ProviderInfo(name=env_name, api_key=key))
        logger.info("[ProviderManager] Loaded %d Groq keys", len(self.providers))

    def _select_provider(self) -> Optional[ProviderInfo]:
        """Return the first healthy provider, or None if all are on cooldown."""
        for prov in self.providers:
            if prov.healthy:
                logger.debug("[ProviderManager] Selecting healthy key %s", prov.name)
                return prov
        return None

    def _fallback_to_openai(self, system_prompt: str, user_prompt: str, json: bool) -> Any:
        """Simple OpenAI fallback – assumes utils.openai_client provides `OpenAIClient`.
        The method mirrors the Groq interface (chat / chat_json)."""
        try:
            from utils.openai_client import OpenAIClient
        except Exception as exc:
            logger.error("OpenAI fallback unavailable: %s", exc)
            raise RuntimeError("No OpenAI client available for fallback")
        client = OpenAIClient()
        if json:
            return client.chat_json(system_prompt, user_prompt)
        else:
            return client.chat(system_prompt, user_prompt)

    def request(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        json: bool = False,
        **kwargs: Any,
    ) -> Any:
        """Attempt an LLM request using the Groq key pool.

        Parameters
        ----------
        system_prompt, user_prompt: passed straight to the underlying client.
        json: if True, `chat_json` is called and the parsed dict is returned.
        kwargs: currently ignored – accepted for forward‑compatibility.
        """
        # Try each Groq key in order
        for prov in self.providers:
            if not prov.healthy:
                continue
            try:
                client = GroqClient(api_key=prov.api_key)
                if json:
                    result = client.chat_json(system_prompt, user_prompt)
                else:
                    result = client.chat(system_prompt, user_prompt)
                # Success – record and return
                self.health.record_success("Groq")
                logger.info("[ProviderManager] %s succeeded", prov.name)
                return result
            except GroqClientError as exc:
                msg = str(exc).lower()
                # Determine if this is a permanent quota/limit error
                permanent = any(tok in msg for tok in ("quota", "rate limit", "invalid", "expired"))
                cooldown = 3600 if permanent else 300  # 1h for permanent, 5m for transient
                prov.mark_cooldown(cooldown)
                self.health.record_failure("Groq", reason=msg, is_permanent=permanent)
                logger.warning(
                    "[ProviderManager] %s failed (%s); moving to next key",
                    prov.name,
                    "permanent" if permanent else "transient",
                )
                continue
        # All Groq keys exhausted – fallback chain
        logger.info("[ProviderManager] Groq pool exhausted, falling back to OpenAI")
        return self._fallback_to_openai(system_prompt, user_prompt, json)
