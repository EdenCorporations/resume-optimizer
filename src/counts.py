"""The only two things counted: checks a day, and the department a student picks.

No name, address or resume goes with either, and nothing ties one to the other.
There is no page that shows them. They are read straight from the store:
``ro:count:checks:YYYY-MM-DD`` and ``ro:count:dept:YYYY-MM:<id>``, both by the date in India.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Callable

from src.storage import Store, StoreError

INDIA = timezone(timedelta(hours=5, minutes=30))

# Panimalar Engineering College's undergraduate and postgraduate courses (www.panimalar.ac.in),
# under the names students use. An id is part of a stored key, so do not rename one.
DEPARTMENTS = {
    "cse": "CSE",
    "it": "IT",
    "ece": "ECE",
    "eee": "EEE",
    "eie": "EIE",
    "mech": "Mechanical",
    "civil": "Civil",
    "aids": "AI & DS",
    "aiml": "AI & ML",
    "csbs": "CSBS",
    "cce": "CCE",
    "me-cse": "M.E. CSE",
    "me-cs": "M.E. Communication Systems",
    "mba": "MBA",
    "other": "Other",
}


class Counts:
    def __init__(self, store: Store, clock: Callable[[], float] = time.time):
        self._store = store
        self._clock = clock

    def check(self) -> None:
        self._add(f"checks:{self._now():%Y-%m-%d}")

    def department(self, department: str) -> bool:
        return self._add(f"dept:{self._now():%Y-%m}:{department}")

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self._clock(), INDIA)

    def _add(self, name: str) -> bool:
        """False if the store is down. A count is never worth failing or logging a request for."""
        try:
            self._store.execute("INCR", f"ro:count:{name}")
        except StoreError:
            return False
        return True
