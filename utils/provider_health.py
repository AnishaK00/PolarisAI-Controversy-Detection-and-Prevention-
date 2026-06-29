"""Provider health tracking and fallback orchestration."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from threading import Lock
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class ProviderStats:
    """Track provider health and failure patterns."""

    name: str
    consecutive_failures: int = 0
    total_failures: int = 0
    total_successes: int = 0
    last_failure_time: Optional[float] = None
    last_failure_reason: str = ""
    is_degraded: bool = False
    cooldown_until: float = 0.0

    def record_success(self) -> None:
        """Record successful API call."""
        self.consecutive_failures = 0
        self.total_successes += 1

    def record_failure(self, reason: str = "", is_permanent: bool = False) -> None:
        """Record failed API call."""
        self.consecutive_failures += 1
        self.total_failures += 1
        self.last_failure_time = time.time()
        self.last_failure_reason = reason

        # Mark degraded after 3 consecutive failures
        if self.consecutive_failures >= 3:
            self.is_degraded = True
            # Set cooldown: 60s after 3 failures, 300s after 5
            if self.consecutive_failures >= 5:
                self.cooldown_until = time.time() + 300
                logger.warning(
                    "[%s] PROVIDER DEGRADED — %d consecutive failures | "
                    "Cooldown for 5 minutes | Reason: %s",
                    self.name,
                    self.consecutive_failures,
                    reason,
                )
            elif self.consecutive_failures == 3:
                self.cooldown_until = time.time() + 60
                logger.warning(
                    "[%s] Provider entering cooldown (60s) after %d failures | Reason: %s",
                    self.name,
                    self.consecutive_failures,
                    reason,
                )

        # Permanent errors skip retries
        if is_permanent:
            self.consecutive_failures = 10  # Force degraded
            self.is_degraded = True
            self.cooldown_until = time.time() + 300
            logger.error(
                "[%s] PERMANENT ERROR — disabling provider for 5 minutes | Reason: %s",
                self.name,
                reason,
            )

    def should_try(self) -> bool:
        """Check if provider should be used."""
        if not self.is_degraded:
            return True

        # Check if cooldown has expired
        if time.time() > self.cooldown_until:
            logger.info("[%s] Cooldown expired, re-enabling provider", self.name)
            self.consecutive_failures = 0
            self.is_degraded = False
            return True

        return False

    def get_summary(self) -> dict:
        """Return provider health summary."""
        return {
            "name": self.name,
            "status": "⚠️  DEGRADED" if self.is_degraded else "✅ OK",
            "consecutive_failures": self.consecutive_failures,
            "total_failures": self.total_failures,
            "total_successes": self.total_successes,
            "last_failure_reason": self.last_failure_reason,
            "cooldown_until": self.cooldown_until,
            "cooldown_remaining_sec": max(0, self.cooldown_until - time.time()),
        }


class ProviderHealthTracker:
    """Central health tracker for all LLM providers."""

    def __init__(self):
        self._providers: dict[str, ProviderStats] = {}
        self._lock = Lock()
        self._fallback_chain: list[str] = []  # Track which provider succeeded

    def get_provider(self, name: str) -> ProviderStats:
        """Get or create provider stats."""
        with self._lock:
            if name not in self._providers:
                self._providers[name] = ProviderStats(name)
            return self._providers[name]

    def record_success(self, provider: str) -> None:
        """Record successful API call."""
        stats = self.get_provider(provider)
        with self._lock:
            stats.record_success()
        logger.debug("[%s] Success recorded", provider)

    def record_failure(
        self,
        provider: str,
        reason: str = "",
        is_permanent: bool = False,
    ) -> None:
        """Record failed API call."""
        stats = self.get_provider(provider)
        with self._lock:
            stats.record_failure(reason, is_permanent)

    def should_try_provider(self, provider: str) -> bool:
        """Check if provider should be attempted."""
        stats = self.get_provider(provider)
        should_try = stats.should_try()

        if not should_try:
            remaining = max(0, stats.cooldown_until - time.time())
            logger.debug(
                "[%s] Provider on cooldown (%.0fs remaining)",
                provider,
                remaining,
            )

        return should_try

    def record_fallback_used(self, provider: str) -> None:
        """Record which fallback provider succeeded."""
        self._fallback_chain.append(provider)
        logger.info("[FALLBACK] Using %s (fallback chain: %s)", provider, " → ".join(self._fallback_chain))

    def get_fallback_chain(self) -> list[str]:
        """Get sequence of fallback providers used."""
        return self._fallback_chain.copy()

    def print_health_report(self) -> None:
        """Log health status for all providers."""
        logger.info("=" * 60)
        logger.info("📊 PROVIDER HEALTH REPORT")
        logger.info("=" * 60)

        for provider_name in sorted(self._providers.keys()):
            stats = self.get_provider(provider_name)
            summary = stats.get_summary()
            logger.info(
                "%s | Failures: %d | Successes: %d | Last reason: %s",
                summary["status"],
                summary["consecutive_failures"],
                summary["total_successes"],
                summary["last_failure_reason"][:60],
            )

        if self._fallback_chain:
            logger.info("🔗 Fallback chain used: %s", " → ".join(self._fallback_chain))

        logger.info("=" * 60)


# Global provider health tracker
_health_tracker = ProviderHealthTracker()


def get_health_tracker() -> ProviderHealthTracker:
    """Get global health tracker instance."""
    return _health_tracker
