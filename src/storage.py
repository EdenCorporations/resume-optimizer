"""Shared state: Upstash Redis over REST, or an in-memory stand-in.

Both stores take the same Redis commands, so the rest of the app is written once
and the tests can run the real REST client against the in-memory store.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Protocol, Sequence

import httpx

Command = Sequence[Any]


class StoreError(RuntimeError):
    """The shared store could not be reached or refused a command."""


class Store(Protocol):
    shared: bool

    def pipeline(self, commands: Sequence[Command], atomic: bool = False) -> list[Any]: ...

    def execute(self, *command: Any) -> Any: ...


class UpstashStore:
    """Minimal Upstash REST client. Error text never includes command arguments."""

    shared = True

    def __init__(self, url: str, token: str, client: httpx.Client | None = None):
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}"}
        self._client = client or httpx.Client(timeout=5.0)

    def pipeline(self, commands: Sequence[Command], atomic: bool = False) -> list[Any]:
        if not commands:
            return []
        path = "/multi-exec" if atomic else "/pipeline"
        body = [[str(part) for part in command] for command in commands]
        try:
            response = self._client.post(self._url + path, json=body, headers=self._headers)
        except httpx.HTTPError as exc:
            raise StoreError(f"Redis request failed ({type(exc).__name__})") from None
        if response.status_code != 200:
            raise StoreError(f"Redis returned HTTP {response.status_code}")
        try:
            rows = response.json()
        except ValueError:
            raise StoreError("Redis returned an unreadable response") from None
        if not isinstance(rows, list) or any("error" in row for row in rows):
            raise StoreError("Redis rejected a command")
        return [row.get("result") for row in rows]

    def execute(self, *command: Any) -> Any:
        return self.pipeline([command])[0]


class MemoryStore:
    """The subset of Redis this app uses, for tests and local development."""

    shared = False

    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._data: dict[str, Any] = {}
        self._expires: dict[str, float] = {}
        self._lock = threading.RLock()

    def pipeline(self, commands: Sequence[Command], atomic: bool = False) -> list[Any]:
        with self._lock:
            return [self._run([str(part) for part in command]) for command in commands]

    def execute(self, *command: Any) -> Any:
        return self.pipeline([command])[0]

    # -- internals ---------------------------------------------------------

    def _live(self, key: str) -> Any:
        expiry = self._expires.get(key)
        if expiry is not None and expiry <= self._clock():
            self._data.pop(key, None)
            self._expires.pop(key, None)
        return self._data.get(key)

    def _hash(self, key: str) -> dict[str, str]:
        if self._live(key) is None:
            self._data[key] = {}
        return self._data[key]

    def _run(self, command: list[str]) -> Any:
        name, args = command[0].upper(), command[1:]
        handler = getattr(self, f"_cmd_{name.lower()}", None)
        if handler is None:
            raise StoreError(f"Unsupported command {name}")
        return handler(*args)

    def _cmd_get(self, key):
        return self._live(key)

    def _cmd_mget(self, *keys):
        return [self._live(key) for key in keys]

    def _cmd_set(self, key, value, *options):
        flags = [option.upper() for option in options]
        if "NX" in flags and self._live(key) is not None:
            return None
        self._data[key] = value
        self._expires.pop(key, None)
        if "EX" in flags:
            self._expires[key] = self._clock() + int(options[flags.index("EX") + 1])
        return "OK"

    def _cmd_del(self, *keys):
        removed = sum(1 for key in keys if self._live(key) is not None)
        for key in keys:
            self._data.pop(key, None)
            self._expires.pop(key, None)
        return removed

    def _cmd_incr(self, key):
        value = int(self._live(key) or 0) + 1
        self._data[key] = str(value)
        return value

    def _cmd_expire(self, key, seconds, *_):
        if self._live(key) is None:
            return 0
        self._expires[key] = self._clock() + int(seconds)
        return 1

    def _cmd_ttl(self, key):
        if self._live(key) is None:
            return -2
        expiry = self._expires.get(key)
        return -1 if expiry is None else max(0, round(expiry - self._clock()))

    def _cmd_hset(self, key, *pairs):
        table = self._hash(key)
        fields = dict(zip(pairs[::2], pairs[1::2]))
        added = sum(1 for field in fields if field not in table)
        table.update(fields)
        return added

    def _cmd_hsetnx(self, key, field, value):
        table = self._hash(key)
        if field in table:
            return 0
        table[field] = value
        return 1

    def _cmd_hget(self, key, field):
        return (self._live(key) or {}).get(field)

    def _cmd_hmget(self, key, *fields):
        table = self._live(key) or {}
        return [table.get(field) for field in fields]

    def _cmd_hdel(self, key, *fields):
        table = self._live(key) or {}
        return sum(1 for field in fields if table.pop(field, None) is not None)

    def _cmd_hkeys(self, key):
        return list((self._live(key) or {}).keys())

    def _cmd_hgetall(self, key):
        return [part for pair in (self._live(key) or {}).items() for part in pair]  # flat, as Upstash sends it

    def _cmd_hlen(self, key):
        return len(self._live(key) or {})


def make_store(redis_url: str, redis_token: str) -> Store:
    if redis_url and redis_token:
        return UpstashStore(redis_url, redis_token)
    return MemoryStore()
