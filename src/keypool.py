"""Round-robin pool of Groq keys: the owner's key, plus donated keys if enabled.

With ``use_donated`` off, stored keys are never decrypted, counted or used. They stay in the
store only so that their donors can still remove them.

All shared state lives in the store, so every serverless instance sees the same
rotation counter, cooldowns, quarantines and dropped models.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from typing import Callable, Sequence

from src.storage import MemoryStore, Store, StoreError
from src.vault import Vault, VaultError

logger = logging.getLogger(__name__)

KEYS = "ro:keys"                # hash: key id -> JSON record holding the ciphertext
FINGERPRINTS = "ro:fingerprints"  # hash: fingerprint -> key id
REMOVALS = "ro:removals"        # hash: removal token hash -> key id
QUARANTINE = "ro:quarantine"    # hash: key id -> time it was rejected
CURSOR = "ro:cursor"

WINDOW = 8                      # keys loaded per round trip
MAX_WINDOWS = 6
DROP_SECONDS = 6 * 3600         # a dropped model is retried after this long
MAX_COOLDOWN = 24 * 3600
OWNER_PREFIX = "owner-"


@dataclass(frozen=True)
class Candidate:
    key_id: str
    api_key: str
    model: str

    def __repr__(self) -> str:  # never let a key reach a log or traceback
        return f"Candidate(key_id={self.key_id!r}, model={self.model!r})"


def owner_id(api_key: str) -> str:
    # Derived from the key, so replacing a rejected owner key starts clean.
    return OWNER_PREFIX + hashlib.sha256(api_key.encode()).hexdigest()[:12]


def _cooldown_key(key_id: str, model: str) -> str:
    return f"ro:cooldown:{key_id}:{model}"


def _drop_key(model: str) -> str:
    return f"ro:dropped:{model}"


class KeyPool:
    def __init__(
        self,
        store: Store,
        vault: Vault,
        owner_key: str = "",
        clock: Callable[[], float] = time.time,
        use_donated: bool = False,
    ):
        self._store = store
        self._vault = vault
        self._use_donated = use_donated
        self._owner_key = owner_key
        self._owner_id = owner_id(owner_key) if owner_key else ""
        self._clock = clock
        self._local = MemoryStore(clock)  # used only while the shared store is down

    # -- selection ---------------------------------------------------------

    def candidates(self, models: Sequence[str], limit: int) -> tuple[list[Candidate], float | None]:
        """Ready (key, model) pairs in the order to try them.

        Also returns the seconds until the first cooling pair is ready again,
        or None when nothing is cooling.
        """
        try:
            return self._select(self._store, models, limit)
        except StoreError as exc:
            logger.warning("Key pool store unavailable, using the owner key only: %s", exc)
            return self._select(self._local, models, limit)

    def _select(self, store: Store, models: Sequence[str], limit: int):
        cursor, stored, quarantined, dropped = store.pipeline([
            ["INCR", CURSOR],
            ["HKEYS", KEYS],
            ["HKEYS", QUARANTINE],
            ["MGET", *[_drop_key(model) for model in models]],
        ])
        live_models = [model for model, flag in zip(models, dropped) if not flag]
        blocked = set(quarantined or [])
        ids = sorted(set(stored or []) - blocked) if self._use_donated else []
        if self._owner_id and self._owner_id not in blocked:
            ids.append(self._owner_id)
        if not ids or not live_models:
            return [], None

        start = (int(cursor) - 1) % len(ids)
        ids = ids[start:] + ids[:start]
        now = self._clock()
        found: list[Candidate] = []
        soonest: float | None = None
        for offset in range(0, min(len(ids), WINDOW * MAX_WINDOWS), WINDOW):
            window = ids[offset:offset + WINDOW]
            pairs = [(key_id, model) for model in live_models for key_id in window]
            records, cooldowns = store.pipeline([
                ["HMGET", KEYS, *window],
                ["MGET", *[_cooldown_key(key_id, model) for key_id, model in pairs]],
            ])
            secrets = self._unlock(window, records)
            for (key_id, model), until in zip(pairs, cooldowns):
                if key_id not in secrets:
                    continue
                remaining = float(until) - now if until else 0.0
                if remaining > 0:
                    soonest = remaining if soonest is None else min(soonest, remaining)
                else:
                    found.append(Candidate(key_id, secrets[key_id], model))
            if len(found) >= limit:
                break
        return found[:limit], soonest

    def _unlock(self, key_ids: Sequence[str], records: Sequence[str | None]) -> dict[str, str]:
        secrets: dict[str, str] = {}
        for key_id, raw in zip(key_ids, records):
            if key_id == self._owner_id:
                secrets[key_id] = self._owner_key
            elif raw:
                try:
                    secrets[key_id] = self._vault.decrypt(json.loads(raw)["ct"], key_id)
                except (VaultError, ValueError, KeyError):
                    logger.error("Skipping stored key %s: it cannot be decrypted", key_id)
        return secrets

    # -- feedback ----------------------------------------------------------

    def _write(self, commands) -> list | None:
        try:
            return self._store.pipeline(commands)
        except StoreError as exc:
            logger.warning("Could not record key state: %s", exc)
            return self._local.pipeline(commands)

    def cool_down(self, candidate: Candidate, seconds: float) -> None:
        seconds = min(max(seconds, 1.0), MAX_COOLDOWN)
        key = _cooldown_key(candidate.key_id, candidate.model)
        self._write([["SET", key, f"{self._clock() + seconds:.3f}", "EX", int(seconds) + 1]])

    def quarantine(self, candidate: Candidate) -> None:
        logger.warning("Quarantined key %s: Groq rejected it", candidate.key_id)
        self._write([["HSET", QUARANTINE, candidate.key_id, int(self._clock())]])

    def model_missing(self, candidate: Candidate, decommissioned: bool) -> None:
        """Drop a model for everyone, without letting one odd key do it alone.

        "Not found" can also mean that this key's project has the model blocked.
        So that answer counts for everyone only from the owner's key or from two
        different donated keys. "Decommissioned" is always about the model.
        """
        self.cool_down(candidate, DROP_SECONDS)
        if not decommissioned and candidate.key_id != self._owner_id:
            misses = f"ro:missing:{candidate.model}"
            result = self._write([
                ["HSET", misses, candidate.key_id, 1],
                ["EXPIRE", misses, DROP_SECONDS],
                ["HLEN", misses],
            ])
            if int(result[2]) < 2:
                return
        logger.warning("Dropped model %s: Groq reports it is unavailable", candidate.model)
        self._write([["SET", _drop_key(candidate.model), 1, "EX", DROP_SECONDS]])

    # -- public health -----------------------------------------------------

    def health(self, models: Sequence[str]) -> dict:
        """Aggregate counts only: no ids, no per-key detail, no key material."""
        stored, quarantined, dropped = self._store.pipeline([
            ["HKEYS", KEYS],
            ["HKEYS", QUARANTINE],
            ["MGET", *[_drop_key(model) for model in models]],
        ])
        blocked = set(quarantined or [])
        stored = stored if self._use_donated else []
        ids = [key_id for key_id in stored or [] if key_id not in blocked]
        if self._owner_id and self._owner_id not in blocked:
            ids.append(self._owner_id)
        live_models = [model for model, flag in zip(models, dropped) if not flag]
        ready = 0
        sample = ids[:100]
        if sample and live_models:
            now = self._clock()
            cooldowns = self._store.execute(
                "MGET", *[_cooldown_key(key_id, model) for key_id in sample for model in live_models]
            )
            width = len(live_models)
            for index in range(len(sample)):
                row = cooldowns[index * width:(index + 1) * width]
                if any(not until or float(until) <= now for until in row):
                    ready += 1
        return {
            "status": "ready" if ready else ("busy" if ids and live_models else "empty"),
            "keys_active": len(ids),
            "keys_ready": ready,
            "keys_resting": len(sample) - ready,
            "keys_paused": len(blocked & set(stored or [])),
            "models_available": len(live_models),
        }


class SessionPool:
    """One visitor's own key, for one request. Nothing is written anywhere."""

    def __init__(self, api_key: str, clock: Callable[[], float] = time.time):
        self._api_key = api_key
        self._clock = clock
        self._until: dict[str, float] = {}
        self.rejected = False

    def candidates(self, models: Sequence[str], limit: int):
        if self.rejected:
            return [], None
        now = self._clock()
        waits = [self._until[m] - now for m in models if self._until.get(m, 0) > now]
        ready = [Candidate("session", self._api_key, m) for m in models if self._until.get(m, 0) <= now]
        return ready[:limit], (min(waits) if waits else None)

    def cool_down(self, candidate: Candidate, seconds: float) -> None:
        self._until[candidate.model] = self._clock() + max(seconds, 1.0)

    def quarantine(self, candidate: Candidate) -> None:
        self.rejected = True

    def model_missing(self, candidate: Candidate, decommissioned: bool) -> None:
        self._until[candidate.model] = self._clock() + DROP_SECONDS
