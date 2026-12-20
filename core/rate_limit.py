"""Per-user fixed-window rate limits for the expensive endpoints.

Keys are the authenticated user id, never the client IP: every caller of the API
has a key, and IP headers behind a proxy are easy to spoof.

Backend: Redis when REDIS_URL is set (shared by all API workers and replicas),
otherwise an in-process counter (one per gunicorn worker, so the effective limit
is per worker; fine for single-process dev).
"""
import logging
import threading
import time
from typing import Callable, Optional

from fastapi import Depends, HTTPException, status

from core.auth import get_current_user
from core.config import get_settings

logger = logging.getLogger(__name__)

_WINDOW_SECONDS = 60


class InMemoryRateLimiter:
    def __init__(self):
        self._counts: dict[str, tuple[int, int]] = {}  # key -> (window, count)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, now: Optional[float] = None) -> tuple[bool, int]:
        """Count one request. Returns (allowed, seconds until the window resets)."""
        now = time.time() if now is None else now
        window = int(now // _WINDOW_SECONDS)
        retry_after = _WINDOW_SECONDS - int(now % _WINDOW_SECONDS)
        with self._lock:
            w, count = self._counts.get(key, (window, 0))
            if w != window:
                count = 0
            count += 1
            self._counts[key] = (window, count)
        return count <= limit, retry_after

    def reset(self) -> None:
        with self._lock:
            self._counts.clear()


class RedisRateLimiter:
    def __init__(self, client):
        self._r = client

    def hit(self, key: str, limit: int, now: Optional[float] = None) -> tuple[bool, int]:
        now = time.time() if now is None else now
        window = int(now // _WINDOW_SECONDS)
        retry_after = _WINDOW_SECONDS - int(now % _WINDOW_SECONDS)
        rkey = f"ratelimit:{key}:{window}"
        pipe = self._r.pipeline()
        pipe.incr(rkey)
        pipe.expire(rkey, _WINDOW_SECONDS * 2)
        count, _ = pipe.execute()
        return int(count) <= limit, retry_after

    def reset(self) -> None:  # pragma: no cover - test helper only
        pass


class _LazyRateLimiter:
    """Resolves the backend on first use (no settings read / connection at import)."""

    def __init__(self):
        self._backend = None
        self._lock = threading.Lock()

    def _resolve(self):
        if self._backend is None:
            with self._lock:
                if self._backend is None:
                    url = get_settings().REDIS_URL
                    if url:
                        import redis

                        self._backend = RedisRateLimiter(
                            redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)
                        )
                    else:
                        self._backend = InMemoryRateLimiter()
        return self._backend

    def __getattr__(self, name: str):
        return getattr(self._resolve(), name)


rate_limiter = _LazyRateLimiter()


def rate_limit(bucket: str, setting: str) -> Callable:
    """FastAPI dependency: allow `settings.<setting>` requests per user per minute
    on `bucket`. A limit of 0 or less disables it."""

    def dependency(user_id: str = Depends(get_current_user)) -> None:
        s = get_settings()
        limit = getattr(s, setting)
        if not s.RATE_LIMIT_ENABLED or limit <= 0:
            return
        try:
            allowed, retry_after = rate_limiter.hit(f"{bucket}:{user_id}", limit)
        except Exception as exc:
            # Fail open: a Redis blip should not take the whole API down. Sessions
            # and the ingestion queue fail loudly on the same outage anyway.
            logger.warning(f"Rate limiter unavailable, allowing request: {exc}")
            return
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Rate limit exceeded ({limit} {bucket} requests per minute). Try again shortly.",
                headers={"Retry-After": str(retry_after)},
            )

    return dependency
