"""Round-robin pool of model keys: the owner's Groq key, plus lent keys if enabled.

With ``use_donated`` off, stored keys are never decrypted, counted or used. They stay in the
store only so that their donors can still remove them.

A key id starts with its provider ("openai-1f2e..."), so keys can be sorted and counted
without unlocking them. Keys lent before there were other providers have a bare id, and are
Groq's.

All shared state lives in the store, so every serverless instance sees the same rotation
counter, cooldowns, quarantines, daily counts and models.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Collection, Iterable, Sequence

from src import providers
from src.catalog import Catalog, Snapshot
from src.providers import Model, Provider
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
DAY = 86400
MISSING_SECONDS = 6 * 3600      # one key that cannot see a model leaves it alone for this long
NO_CREDIT_SECONDS = 12 * 3600   # an account without credit is tried again after this long
MAX_COOLDOWN = 24 * 3600
OWNER_PREFIX = "owner-"


@dataclass(frozen=True)
class Candidate:
    key_id: str
    api_key: str
    provider: Provider
    spec: Model
    cap: int = 0                # requests a day the donor allows, 0 for no limit

    @property
    def model(self) -> str:
        return self.spec.id

    @property
    def costs(self) -> bool:
        return self.provider.bills and not self.spec.free

    def __repr__(self) -> str:  # never let a key reach a log or traceback
        return f"Candidate(key_id={self.key_id!r}, model={self.model!r})"


@dataclass
class Unlocked:
    secret: str
    cap: int = 0


@dataclass
class Choice:
    ready: list[Candidate] = field(default_factory=list)
    wait: float | None = None   # seconds until the first resting pair is ready, None when nothing rests
    no_models: bool = False     # there are keys, but no model any of them may run


def owner_id(api_key: str) -> str:
    # Derived from the key, so replacing a rejected owner key starts clean.
    return OWNER_PREFIX + hashlib.sha256(api_key.encode()).hexdigest()[:12]


def provider_of(key_id: str) -> str:
    """The provider a key belongs to. Bare ids are from before there was more than one."""
    prefix = key_id.split("-", 1)[0]
    return prefix if prefix in providers.BY_ID else "groq"


def _cooldown_key(key_id: str, model: str) -> str:
    return f"ro:cooldown:{key_id}:{model}"


def _rest_key(key_id: str) -> str:
    """Set while the whole key rests: out of credit, or its daily number of requests is used."""
    return f"ro:rest:{key_id}"


class KeyPool:
    def __init__(
        self,
        store: Store,
        vault: Vault,
        owner_key: str = "",
        clock: Callable[[], float] = time.time,
        use_donated: bool = False,
        enabled: Iterable[str] = providers.DEFAULT_ENABLED,
    ):
        self._store = store
        self._vault = vault
        self._use_donated = use_donated
        self._owner_key = owner_key
        self._owner_id = owner_id(owner_key) if owner_key else ""
        self._clock = clock
        self._enabled = frozenset(enabled)
        self._local = MemoryStore(clock)  # used only while the shared store is down
        self.catalog = Catalog(store, clock)

    # -- selection ---------------------------------------------------------

    def candidates(self, kind: str, limit: int, last: Collection[str] = ()) -> Choice:
        """Ready (key, model) pairs in the order to try them. ``kind`` is text or vision.

        Providers named in ``last`` come after all others.
        """
        try:
            return self._select(self._store, kind, limit, last)
        except StoreError as exc:
            logger.warning("Key pool store unavailable, using the owner key only: %s", exc)
            return self._select(self._local, kind, limit, last)

    def _live_ids(self, stored: Sequence[str] | None, quarantined: Sequence[str] | None) -> list[str]:
        blocked = set(quarantined or [])
        ids = [key_id for key_id in stored or [] if provider_of(key_id) in self._enabled] if self._use_donated else []
        ids = sorted(key_id for key_id in ids if key_id not in blocked)
        if self._owner_id and self._owner_id not in blocked:
            ids.append(self._owner_id)
        return ids

    def _select(self, store: Store, kind: str, limit: int, last: Collection[str]) -> Choice:
        cursor, stored, quarantined, *state = store.pipeline([
            ["INCR", CURSOR], ["HKEYS", KEYS], ["HKEYS", QUARANTINE], *Snapshot.COMMANDS,
        ])
        snapshot = Snapshot.read(self._clock(), state)
        ids = self._live_ids(stored, quarantined)
        offers = {name: snapshot.models(providers.BY_ID[name], kind) for name in {provider_of(key_id) for key_id in ids}}

        # Keys that cost their donor nothing go first, and each group takes turns on its own.
        # A key with free and paid models is in both, once for each.
        start = int(cursor) - 1
        groups: dict[tuple[bool, bool], list[str]] = {}
        for key_id in ids:
            provider = providers.BY_ID[provider_of(key_id)]
            for paid in {provider.bills and not model.free for model in offers[provider.id]}:
                groups.setdefault((provider.id in last, paid), []).append(key_id)
        if not groups:
            return Choice(no_models=bool(ids))

        now = self._clock()
        found: list[Candidate] = []
        soonest: float | None = None
        windows = 0
        for (_, paid), group in sorted(groups.items()):
            turn = start % len(group)
            group = group[turn:] + group[:turn]
            for offset in range(0, len(group), WINDOW):
                if len(found) >= limit or windows >= MAX_WINDOWS:
                    break
                windows += 1
                window = group[offset:offset + WINDOW]
                # Everyone's best model first, then everyone's second best, and so on.
                pairs = sorted(
                    ((rank, at, key_id, model) for at, key_id in enumerate(window) for rank, model in enumerate(self._offer(key_id, offers, paid))),
                    key=lambda pair: pair[:2],
                )
                records, rests, cooldowns = store.pipeline([
                    ["HMGET", KEYS, *window],
                    ["MGET", *[_rest_key(key_id) for key_id in window]],
                    ["MGET", *[_cooldown_key(key_id, model.id) for _, _, key_id, model in pairs]],
                ])
                unlocked = self._unlock(window, records)
                resting = dict(zip(window, rests))
                for (_, _, key_id, model), until in zip(pairs, cooldowns):
                    if key_id not in unlocked:
                        continue
                    remaining = max(float(until or 0), float(resting[key_id] or 0)) - now
                    if remaining > 0:
                        soonest = remaining if soonest is None else min(soonest, remaining)
                    else:
                        key = unlocked[key_id]
                        found.append(Candidate(key_id, key.secret, providers.BY_ID[provider_of(key_id)], model, key.cap))
        return Choice(found[:limit], soonest)

    @staticmethod
    def _offer(key_id: str, offers: dict[str, list[Model]], paid: bool) -> list[Model]:
        provider = providers.BY_ID[provider_of(key_id)]
        return [model for model in offers[provider.id] if (provider.bills and not model.free) == paid]

    def _unlock(self, key_ids: Sequence[str], records: Sequence[str | None]) -> dict[str, Unlocked]:
        keys: dict[str, Unlocked] = {}
        for key_id, raw in zip(key_ids, records):
            if key_id == self._owner_id:
                keys[key_id] = Unlocked(self._owner_key)
            elif raw:
                try:
                    record = json.loads(raw)
                    keys[key_id] = Unlocked(self._vault.decrypt(record["ct"], key_id), int(record.get("cap") or 0))
                except (VaultError, ValueError, KeyError, TypeError):
                    logger.error("Skipping stored key %s: it cannot be decrypted", key_id)
        return keys

    def keys_by_provider(self, each: int) -> dict[Provider, list[Candidate]]:
        """Up to ``each`` keys per provider that are fit to ask for a model list, the owner's first."""
        cursor, stored, quarantined = self._store.pipeline([["GET", CURSOR], ["HKEYS", KEYS], ["HKEYS", QUARANTINE]])
        turn = int(cursor or 0)
        by_provider: dict[str, list[str]] = {}
        for key_id in self._live_ids(stored, quarantined):
            by_provider.setdefault(provider_of(key_id), []).append(key_id)
        out = {}
        for name, ids in by_provider.items():
            at = turn % len(ids)
            ids = ids[at:] + ids[:at]
            ids.sort(key=lambda key_id: key_id != self._owner_id)
            window = ids[:WINDOW]
            records, rests = self._store.pipeline([["HMGET", KEYS, *window], ["MGET", *[_rest_key(key_id) for key_id in window]]])
            unlocked = self._unlock(window, records)
            awake = [key_id for key_id, until in zip(window, rests) if float(until or 0) <= self._clock() and key_id in unlocked]
            provider = providers.BY_ID[name]
            if awake:
                out[provider] = [Candidate(key_id, unlocked[key_id].secret, provider, Model(""), unlocked[key_id].cap) for key_id in awake[:each]]
        return out

    # -- a donor's daily limit ---------------------------------------------

    def reserve(self, candidate: Candidate) -> bool:
        """Count one request against the donor's daily limit, before it is sent.

        INCR is atomic, so instances asking at the same moment each get their own number and
        the limit is never passed. If the count cannot be made, the key is not used.
        """
        if not candidate.cap:
            return True
        day, passed = divmod(self._clock(), DAY)
        name = f"ro:used:{candidate.key_id}:{int(day)}"
        try:
            count = int(self._store.pipeline([["INCR", name], ["EXPIRE", name, 2 * DAY]], atomic=True)[0])
        except StoreError:
            return False
        if count >= candidate.cap:
            self._rest(candidate, DAY - passed)
        return count <= candidate.cap

    # -- feedback ----------------------------------------------------------

    def _write(self, commands) -> list:
        try:
            return self._store.pipeline(commands)
        except StoreError as exc:
            logger.warning("Could not record key state: %s", exc)
            return self._local.pipeline(commands)

    def _rest(self, candidate: Candidate, seconds: float) -> None:
        self._write([["SET", _rest_key(candidate.key_id), f"{self._clock() + seconds:.3f}", "EX", int(seconds) + 1]])

    def cool_down(self, candidate: Candidate, seconds: float) -> None:
        seconds = min(max(seconds, 1.0), MAX_COOLDOWN)
        key = _cooldown_key(candidate.key_id, candidate.model)
        self._write([["SET", key, f"{self._clock() + seconds:.3f}", "EX", int(seconds) + 1]])

    def out_of_credit(self, candidate: Candidate) -> None:
        """Not a bad key: the account may be topped up, so it is tried again later."""
        logger.warning("Key %s rests: its account has no credit", candidate.key_id)
        self._rest(candidate, NO_CREDIT_SECONDS)

    def quarantine(self, candidate: Candidate) -> None:
        logger.warning("Quarantined key %s: %s rejected it", candidate.key_id, candidate.provider.name)
        self._write([["HSET", QUARANTINE, candidate.key_id, int(self._clock())]])

    def model_missing(self, candidate: Candidate, decommissioned: bool) -> None:
        """Drop a model for everyone, without letting one odd key do it alone.

        "Not found" can also mean that this key's project has the model blocked.
        So that answer counts for everyone only from the owner's key or from two
        different lent keys. "Decommissioned" is always about the model.
        """
        self.cool_down(candidate, MISSING_SECONDS)
        if not decommissioned and candidate.key_id != self._owner_id:
            misses = f"ro:missing:{candidate.provider.id}:{candidate.model}"
            result = self._write([
                ["HSET", misses, candidate.key_id, 1],
                ["EXPIRE", misses, MISSING_SECONDS],
                ["HLEN", misses],
            ])
            if int(result[2]) < 2:
                return
        logger.warning("Dropped model %s: %s reports it is unavailable", candidate.model, candidate.provider.name)
        self._write(Catalog.drop_commands(candidate.provider.id, candidate.model, self._clock()))

    # -- public health -----------------------------------------------------

    def health(self) -> dict:
        """Totals and provider names only: no ids, no per-key detail, no key material."""
        stored, quarantined, *state = self._store.pipeline([["HKEYS", KEYS], ["HKEYS", QUARANTINE], *Snapshot.COMMANDS])
        snapshot = Snapshot.read(self._clock(), state)
        ids = self._live_ids(stored, quarantined)
        names = [provider.id for provider in providers.ALL if any(provider_of(key_id) == provider.id for key_id in ids)]
        offers = {name: snapshot.models(providers.BY_ID[name], "text") for name in names}
        sample = ids[:100]
        ready = 0
        if sample:
            now = self._clock()
            pairs = [(key_id, model.id) for key_id in sample for model in offers[provider_of(key_id)]]
            rests, cooldowns = self._store.pipeline([
                ["MGET", *[_rest_key(key_id) for key_id in sample]],
                ["MGET", *([_cooldown_key(*pair) for pair in pairs] or [CURSOR])],
            ])
            awake = {key_id for key_id, until in zip(sample, rests) if float(until or 0) <= now}
            ready = len({key_id for (key_id, _), until in zip(pairs, cooldowns) if key_id in awake and float(until or 0) <= now})
        blocked = set(quarantined or [])
        paused = [key_id for key_id in stored or [] if key_id in blocked] if self._use_donated else []
        return {
            "status": "ready" if ready else ("busy" if any(offers.values()) else "empty"),
            "keys_active": len(ids),
            "keys_ready": ready,
            "keys_resting": len(sample) - ready,
            "keys_paused": len(paused),
            "models_available": sum(len(offer) for offer in offers.values()),
            "providers": [providers.BY_ID[name].name for name in names],
        }


class SessionPool:
    """One visitor's own key, for one request. Nothing is written anywhere."""

    def __init__(self, api_key: str, provider: Provider, offers: Sequence[Model], clock: Callable[[], float] = time.time):
        self._api_key = api_key
        self._provider = provider
        self._offers = list(offers)
        self._clock = clock
        self._until: dict[str, float] = {}
        self.rejected = False
        self.no_credit = False

    def candidates(self, kind: str, limit: int, last: Collection[str] = ()) -> Choice:
        if self.rejected or self.no_credit or not self._offers:
            return Choice(no_models=not self._offers)
        now = self._clock()
        waits = [self._until[m.id] - now for m in self._offers if self._until.get(m.id, 0) > now]
        ready = [Candidate("session", self._api_key, self._provider, m) for m in self._offers if self._until.get(m.id, 0) <= now]
        return Choice(ready[:limit], min(waits) if waits else None)

    def reserve(self, candidate: Candidate) -> bool:
        return True

    def cool_down(self, candidate: Candidate, seconds: float) -> None:
        self._until[candidate.model] = self._clock() + max(seconds, 1.0)

    def quarantine(self, candidate: Candidate) -> None:
        self.rejected = True

    def out_of_credit(self, candidate: Candidate) -> None:
        self.no_credit = True

    def model_missing(self, candidate: Candidate, decommissioned: bool) -> None:
        self._until[candidate.model] = self._clock() + MISSING_SECONDS
