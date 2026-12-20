"""In-Memory Sliding-Window Rate Limiter for Cloud Protection (Student 2).

Protects MILP optimization (/api/optimize) and auth endpoints from request floods
without requiring an external Redis server. Respects X-Forwarded-For behind cloud proxies.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Tuple


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding-window rate limiter."""

    def __init__(self) -> None:
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, max_requests: int, window_seconds: int = 60) -> Tuple[bool, int]:
        """
        Record a request if under limit.
        Returns (allowed: bool, retry_after_seconds: int).
        """
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - q[0])) + 1)
                return False, retry_after
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def extract_client_ip(headers: Dict[str, str], client_host: str | None) -> str:
    """Extract real client IP safely behind Render / Fly.io / Cloud Run reverse proxies."""
    fwd = headers.get("x-forwarded-for") or headers.get("X-Forwarded-For")
    if fwd:
        first_ip = fwd.split(",")[0].strip()
        if first_ip:
            return first_ip
    return client_host or "unknown"
