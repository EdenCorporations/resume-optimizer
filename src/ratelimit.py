"""Fixed-window rate limits, shared across instances when Redis is configured."""

from __future__ import annotations

import logging
import time
from typing import Callable

from src.storage import MemoryStore, Store, StoreError

logger = logging.getLogger(__name__)

# bucket: (requests, window in seconds)
LIMITS = {
    "donate": (8, 3600),    # a billing notice or a choice of provider takes a second press
    "identify": (40, 600),
    "remove": (10, 3600),
    "parse": (20, 600),
    "reading": (30, 600),
    "count": (90, 600),     # stages that need no model: marks, comparison, company search
    "analyze": (90, 600),   # one full analysis makes three model calls, and one stronger line two
    "generate": (40, 600),
    "health": (120, 600),
}


class RateLimiter:
    def __init__(self, store: Store, clock: Callable[[], float] = time.time):
        self._store = store
        self._local = MemoryStore(clock)
        self._clock = clock

    def check(self, bucket: str, client: str) -> int:
        """Count one request. Returns 0 if allowed, or the seconds to wait."""
        limit, window = LIMITS[bucket]
        now = self._clock()
        key = f"ro:rate:{bucket}:{client}:{int(now // window)}"
        commands = [["INCR", key], ["EXPIRE", key, window]]
        try:
            count = self._store.pipeline(commands)[0]
        except StoreError as exc:
            logger.warning("Rate limit store unavailable, counting locally: %s", exc)
            count = self._local.pipeline(commands)[0]
        return 0 if int(count) <= limit else max(1, int(window - now % window))
