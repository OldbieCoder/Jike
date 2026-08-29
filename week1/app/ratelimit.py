"""按模型独立的滑动窗口限流（进程内存实现）。"""

import asyncio
import time
from collections import defaultdict, deque


class SlidingWindowLimiter:
    def __init__(self, limits_per_min: dict[str, int], default_limit: int, window_seconds: float = 60.0):
        self.limits = limits_per_min
        self.default_limit = default_limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def allow(self, model: str) -> bool:
        limit = self.limits.get(model, self.default_limit)
        if limit <= 0:
            return True
        now = time.monotonic()
        async with self._lock:
            hits = self._hits[model]
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            return True
