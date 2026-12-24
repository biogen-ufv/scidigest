from __future__ import annotations

import ipaddress
import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status


class SlidingWindowLimiter:
    """
    Minimal in-process sliding-window rate limiter.

    Good enough for the single-process deployment used here (one uvicorn worker,
    which the in-process scheduler already requires). With several workers or
    hosts, move this to Redis or to the reverse proxy.
    """

    def __init__(self, max_events: int, window_seconds: float) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        """Record an event for `key`; return False if the limit is exceeded."""
        now = time.monotonic()
        with self._lock:
            bucket = self._events.setdefault(key, deque())
            while bucket and now - bucket[0] > self.window_seconds:
                bucket.popleft()
            if len(bucket) >= self.max_events:
                return False
            bucket.append(now)
            if len(self._events) > 10_000:
                self._prune(now)
            return True

    def _prune(self, now: float) -> None:
        stale = [k for k, b in self._events.items() if not b or now - b[-1] > self.window_seconds]
        for k in stale:
            del self._events[k]

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


def _is_private(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback


def client_ip(request: Request) -> str:
    """
    Best-effort client IP. The backend port is bound to 127.0.0.1 and only reached
    through Apache (or the Next.js proxy), so X-Forwarded-For is trusted only when the
    direct peer is a private/loopback address. The right-most entry is the one appended
    by our own proxy; left-most entries can be forged by the client.
    """
    peer = request.client.host if request.client else ""
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded and (not peer or _is_private(peer) or peer == "testclient"):
        candidate = forwarded.split(",")[-1].strip()
        if candidate:
            return candidate
    return peer or "unknown"


def enforce(limiter: SlidingWindowLimiter, key: str, message: str) -> None:
    if not limiter.hit(key):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=message)
