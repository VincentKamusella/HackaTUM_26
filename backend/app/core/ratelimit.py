"""Per-user sliding-window rate limit for LLM-backed endpoints (protects API budget and the demo)."""

import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, status

from app.api.deps import CurrentUser
from app.models import User

_hits: dict[tuple[str, int], deque] = defaultdict(deque)


def rate_limit(bucket: str, limit: int, window_seconds: int = 60):
    """FastAPI dependency: at most `limit` calls per user per window for this bucket."""

    async def check(user: CurrentUser) -> User:
        now = time.monotonic()
        hits = _hits[(bucket, user.id)]
        while hits and now - hits[0] > window_seconds:
            hits.popleft()
        if len(hits) >= limit:
            retry = int(window_seconds - (now - hits[0])) + 1
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                f"Zu viele Anfragen – bitte in {retry} s erneut versuchen",
                headers={"Retry-After": str(retry)},
            )
        hits.append(now)
        return user

    return Depends(check)


def reset() -> None:
    _hits.clear()
