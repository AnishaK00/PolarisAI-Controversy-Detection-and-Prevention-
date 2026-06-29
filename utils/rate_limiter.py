"""Global rate limiter for API requests (sliding window token bucket)."""

from __future__ import annotations

import logging
import time
from threading import Lock
from typing import Optional

logger = logging.getLogger(__name__)


class RateLimiter:
    """
    Token bucket rate limiter with sliding window.
    Prevents rate-limit errors by enforcing minimum delays between requests.
    """

    def __init__(
        self,
        name: str,
        requests_per_minute: float = 3.0,  # Default: 3 RPM (safe for free tier)
        max_wait_seconds: float = 300.0,  # Max 5 mins to wait
    ):
        self.name = name
        self.rpm = requests_per_minute
        self.max_wait = max_wait_seconds
        self.min_interval = 60.0 / requests_per_minute  # Seconds between requests
        self.last_request_time: Optional[float] = None
        self._lock = Lock()

    def acquire(self, blocking: bool = True, timeout: Optional[float] = None) -> bool:
        """
        Acquire permission to make a request.
        
        Args:
            blocking: If True, wait until ready. If False, raise if not ready.
            timeout: Max time to wait (overrides self.max_wait if set).
            
        Returns:
            True if acquired, False if timeout exceeded and not blocking.
            
        Raises:
            TimeoutError if timeout exceeded during wait.
        """
        timeout = min(timeout or self.max_wait, self.max_wait)
        start_time = time.time()

        with self._lock:
            while True:
                now = time.time()
                
                # First request always allowed
                if self.last_request_time is None:
                    self.last_request_time = now
                    logger.debug(
                        "[%s] First request — proceeding (%.1f RPM)",
                        self.name, self.rpm
                    )
                    return True
                
                # Check if minimum interval has elapsed
                elapsed_since_last = now - self.last_request_time
                if elapsed_since_last >= self.min_interval:
                    self.last_request_time = now
                    logger.debug(
                        "[%s] Rate limit OK — %.2fs since last request",
                        self.name, elapsed_since_last
                    )
                    return True
                
                # Need to wait
                wait_needed = self.min_interval - elapsed_since_last
                total_waited = now - start_time
                
                if not blocking:
                    return False
                
                if total_waited + wait_needed > timeout:
                    raise TimeoutError(
                        f"[{self.name}] Rate limit wait exceeded {timeout}s "
                        f"(needed {total_waited + wait_needed:.1f}s)"
                    )
                
                logger.debug(
                    "[%s] Rate limited — waiting %.2fs (total %d RPM)",
                    self.name, wait_needed, self.rpm
                )
                time.sleep(wait_needed)


# Global rate limiters for each API
_limiters: dict[str, RateLimiter] = {}
_limiter_lock = Lock()


def get_rate_limiter(
    api_name: str,
    requests_per_minute: float = 3.0,
    max_wait_seconds: float = 300.0,
) -> RateLimiter:
    """Get or create a rate limiter for an API."""
    global _limiters
    
    with _limiter_lock:
        key = f"{api_name}:{requests_per_minute}"
        if key not in _limiters:
            _limiters[key] = RateLimiter(
                api_name,
                requests_per_minute=requests_per_minute,
                max_wait_seconds=max_wait_seconds,
            )
        return _limiters[key]
