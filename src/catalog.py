"""Which models are available, tested and working, shared by every server instance.

Three Redis hashes, one field per provider or model, so that two instances never overwrite
each other's work:

  ro:catalog    provider -> its last good model list, kept until a newer one arrives
  ro:qualified  provider/model -> the result of our small fixed test
  ro:dropped    provider/model -> until when a model the provider refused is left alone

The Groq models in ``src/models.py`` are trusted without a test: the owner chose them. Any
other model is used only after it has passed.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

from src import models, providers
from src.providers import Model, Provider
from src.storage import Store

logger = logging.getLogger(__name__)

CATALOG = "ro:catalog"
QUALIFIED = "ro:qualified"
DROPPED = "ro:dropped"

DROP_SECONDS = 6 * 3600             # a dropped model may be tried again after this long
PASS_SECONDS = 30 * 86400           # test again after a month
FAIL_SECONDS = 7 * 86400            # a failed model gets another chance after a week
TEST_VERSION = 1                    # raise this when the test in src/maintain.py changes
KEEP = 16                           # models stored per provider: the best ones by score
USE = 4                             # models offered per key


def field_name(provider_id: str, model_id: str) -> str:
    return f"{provider_id}/{model_id}"


def _pairs(raw) -> dict[str, str]:
    """HGETALL as a dictionary. Upstash answers with a flat list."""
    if isinstance(raw, dict):
        return raw
    raw = raw or []
    return dict(zip(raw[::2], raw[1::2]))


@dataclass
class Snapshot:
    """The shared state at one moment, read in one round trip."""

    now: float
    lists: dict[str, dict] = field(default_factory=dict)
    tests: dict[str, dict] = field(default_factory=dict)
    dropped: dict[str, float] = field(default_factory=dict)

    @classmethod
    def read(cls, now: float, replies: Sequence) -> "Snapshot":
        def parse(raw) -> dict[str, dict]:
            out = {}
            for name, value in _pairs(raw).items():
                try:
                    out[name] = json.loads(value)
                except ValueError:
                    logger.error("Skipping an unreadable catalog entry")
            return out
        return cls(now, parse(replies[0]), parse(replies[1]), {name: float(until) for name, until in _pairs(replies[2]).items()})

    COMMANDS = (["HGETALL", CATALOG], ["HGETALL", QUALIFIED], ["HGETALL", DROPPED])

    def is_dropped(self, provider_id: str, model_id: str) -> bool:
        return self.dropped.get(field_name(provider_id, model_id), 0) > self.now

    def listed(self, provider_id: str) -> list[Model]:
        return [Model.unpack(row) for row in self.lists.get(provider_id, {}).get("models", [])]

    def test(self, provider_id: str, model_id: str) -> dict | None:
        """A test result that still counts, or None when the model has to be tested (again)."""
        result = self.tests.get(field_name(provider_id, model_id))
        if not result or result.get("v") != TEST_VERSION:
            return None
        return result if result["at"] + (PASS_SECONDS if result["ok"] else FAIL_SECONDS) > self.now else None

    def passed(self, provider: Provider, kind: str) -> list[Model]:
        """Tested models that are listed now, free ones first and then by score."""
        rows = []
        for model in self.listed(provider.id):
            result = self.test(provider.id, model.id)
            if result and result["ok"] and provider.usable(model) and fits(model, kind) and not self.is_dropped(provider.id, model.id):
                model = Model.unpack({**model.pack(), "json": result.get("json", model.json)})
                rows.append((providers.order(model, result.get("ms")), model))
        return [model for _, model in sorted(rows, key=lambda row: row[0])]

    def models(self, provider: Provider, kind: str) -> list[Model]:
        """What a key of this provider may run, best first."""
        if provider.id != "groq":
            return self.passed(provider, kind)[:USE]
        chosen = models.groq_vision_models() if kind == "vision" else models.groq_text_models()
        known = {model.id: model for model in self.listed("groq")}
        ids = self.lists.get("groq", {}).get("ids")
        alive = [
            known.get(name) or trusted(name, kind) for name in chosen
            if (ids is None or name in ids) and not self.is_dropped("groq", name)
        ]
        if len(alive) < 2 and kind == "text" or not alive:
            alive += [model for model in self.passed(provider, kind) if model.id not in {row.id for row in alive}]
        return alive


def fits(model: Model, kind: str) -> bool:
    return model.kind == "vision" or model.kind == kind


def trusted(name: str, kind: str) -> Model:
    """A Groq model from src/models.py or the environment, described without asking Groq."""
    return Model(name, kind, json="schema" if name in models.JSON_SCHEMA_MODELS else "object")


class Catalog:
    def __init__(self, store: Store, clock: Callable[[], float] = time.time):
        self._store = store
        self._clock = clock

    def snapshot(self) -> Snapshot:
        return Snapshot.read(self._clock(), self._store.pipeline(Snapshot.COMMANDS))

    def save(self, provider: Provider, found: Iterable[Model], merge: bool = False) -> int:
        """Store a provider's list. ``merge`` only adds, for a list that comes from one donor's key."""
        found = {model.id: model for model in found}
        ids = set(found)
        if merge:
            old = Snapshot.read(self._clock(), [["x", raw] if (raw := self._store.execute("HGET", CATALOG, provider.id)) else [], [], []]).lists.get("x", {})
            found = {**{row["id"]: Model.unpack(row) for row in old.get("models", [])}, **found}
            ids |= set(old.get("ids", []))
        fit = sorted((model for model in found.values() if provider.usable(model)), key=providers.order)
        # A long list of cheap models must not crowd out the free ones, nor the other way round.
        kept = [model for model in fit if model.free][:KEEP // 2] + [model for model in fit if not model.free][:KEEP]
        record = {"at": int(self._clock()), "models": [model.pack() for model in kept]}
        if provider.id == "groq":
            record["ids"] = sorted(ids & {*models.groq_text_models(), *models.groq_vision_models()})
        self._store.execute("HSET", CATALOG, provider.id, json.dumps(record, separators=(",", ":")))
        return len(kept)

    def record_test(self, provider: Provider, model: Model, ok: bool, milliseconds: float, mode: str | None) -> None:
        result = {"ok": ok, "ms": int(milliseconds), "at": int(self._clock()), "v": TEST_VERSION, "json": mode}
        self._store.execute("HSET", QUALIFIED, field_name(provider.id, model.id), json.dumps(result, separators=(",", ":")))

    @staticmethod
    def drop_commands(provider_id: str, model_id: str, now: float) -> list[list]:
        name = field_name(provider_id, model_id)
        return [["HSET", DROPPED, name, f"{now + DROP_SECONDS:.0f}"], ["HDEL", QUALIFIED, name]]

    def tidy(self, snapshot: Snapshot) -> None:
        """Forget old drops, and tests that no longer count."""
        gone = [name for name, until in snapshot.dropped.items() if until <= snapshot.now]
        stale = [name for name in snapshot.tests if snapshot.test(*name.split("/", 1)) is None]
        self._store.pipeline([[*command, *names] for command, names in ((["HDEL", DROPPED], gone), (["HDEL", QUALIFIED], stale)) if names])
