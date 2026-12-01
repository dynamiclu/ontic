"""进程内滑动窗口限流。

单进程部署（uvicorn 单 worker）够用；多 worker 部署需换成 Redis/外部限流，这里不实现。
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, limit: int, window_seconds: float) -> bool:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > window_seconds:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


_limiter = SlidingWindowLimiter()


def enforce(key: str, *, limit: int, window_seconds: float, scope: str = "请求") -> None:
    """超过限额抛 429；这是对昂贵 LLM/STT 调用的成本护栏。"""
    if not _limiter.allow(key, limit, window_seconds):
        raise HTTPException(
            status_code=429,
            detail=f"{scope}过于频繁，请稍后再试（每 {int(window_seconds)} 秒最多 {limit} 次）",
        )
