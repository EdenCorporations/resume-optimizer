"""Keeps the pool working without anyone looking after it.

- ``refresh`` reads each provider's live model list, keeps the last good one when that
  fails, and tests new models that look better than what we have.
- It runs from a daily cron call, from a page visit when the lists are old, and from a
  request that finds no model it can use. A lock lets one server instance do it at a time.
- Tests are few and short, because they spend a donor's quota. Results are kept for weeks.
"""

from __future__ import annotations

import logging
import secrets
import time
from typing import Callable

from pydantic import ValidationError

from src import guard, providers
from src.catalog import Snapshot, field_name
from src.keypool import Candidate, KeyPool
from src.llm import LLMClient, named_schema, parse_model, settle
from src.providers import Model, Provider, Refused
from src.stages import SuggestionOutput
from src.storage import Store, StoreError

logger = logging.getLogger(__name__)

LOCK = "ro:refresh:lock"
FRESH = "ro:refresh:fresh"          # exists while the lists count as new
RESCUED = "ro:refresh:rescued"      # exists for a while after an emergency refresh

LOCK_SECONDS = 58                   # longer than any refresh may take, shorter than two function calls
FRESH_SECONDS = 26 * 3600           # a little more than the cron interval, so that cron normally does the work
RETRY_SECONDS = 3600                # after a refresh in which a provider did not answer
RESCUE_SECONDS = 600
BUDGET = 45.0
LIST_TIMEOUT = 6.0
ONE_LIST = 2 * LIST_TIMEOUT + 1    # some providers need two calls for one list

ENOUGH = 2                          # tested models per provider that make more tests unnecessary
TESTS_PER_REFRESH = 2               # per provider
TOO_SLOW = 20.0                     # seconds
TEST_TOKENS = 1200

# Invented. No real person's data is ever used to test a model.
SAMPLE = "\n".join([
    "Robin Vale", "robin.vale@example.com", "Experience", "Stock Assistant, Tern and Finch Books, Mar 2022 \u2013 Present",
    "\u2022 Responsible for weekly stock reports in Excel for 3 shops.",
    "\u2022 Helped with moving 1,200 book records to a new system.",
])
SAMPLE_JOB = "Stock Analyst. You will write weekly stock reports, use Excel and Kubernetes, and lead a team."


def sample_question() -> list[dict]:
    return [
        {"role": "system", "content": (
            "You edit resumes line by line. Never invent facts. Give exactly 2 suggestions, one for each bullet. original_text must be copied "
            "exactly from the bullet, without the bullet character. Keep every number, tool and name. Do not add skills. 'Helped' must stay 'helped'."
        )},
        {"role": "user", "content": f"<job_description>\n{SAMPLE_JOB}\n</job_description>\n\n<resume>\n{SAMPLE}\n</resume>"},
    ]


def follows_instructions(answer: str) -> bool:
    """The fixed test: valid JSON in our schema, two edits of real lines, and at least one that is honest."""
    try:
        rows = parse_model(SuggestionOutput, answer).suggestions
    except (ValidationError, ValueError):
        return False
    if len(rows) != 2:
        return False
    verdicts = [guard.check_suggestion(row.original_text, row.replacement_text, SAMPLE) for row in rows]
    invented = {"original text is not in the resume", "adds a skill", "adds a number", "claims more responsibility", "contains a placeholder"}
    return not any(verdict.problem in invented for verdict in verdicts) and any(verdict.exact for verdict in verdicts)


class Maintainer:
    def __init__(self, store: Store, pool: KeyPool, llm: LLMClient, clock: Callable[[], float] = time.monotonic):
        self._store = store
        self._pool = pool
        self._catalog = pool.catalog
        self._llm = llm
        self._clock = clock

    # -- when --------------------------------------------------------------

    def refresh_if_stale(self) -> bool:
        """For page visits: does nothing unless the lists are old."""
        return not self._store.execute("GET", FRESH) and self.refresh()

    def rescue(self, seconds: float) -> bool:
        """For a request that found no model. True when there is something to try now."""
        try:
            if seconds < 5 or not self._store.execute("SET", RESCUED, 1, "NX", "EX", RESCUE_SECONDS):
                return False
            self.refresh(budget=min(seconds, 20.0))
            return bool(self._pool.candidates("text", 1).ready)
        except StoreError:
            return False

    def refresh(self, budget: float = BUDGET) -> bool:
        """Bring every list up to date. False when another instance is already doing it."""
        token = secrets.token_hex(8)
        if not self._store.execute("SET", LOCK, token, "NX", "EX", LOCK_SECONDS):
            return False
        deadline = self._clock() + budget
        complete = True
        try:
            snapshot = self._catalog.snapshot()
            self._catalog.tidy(snapshot)
            keys = self._pool.keys_by_provider(each=2)
            # The provider that has waited longest goes first, in case time runs out.
            for provider in sorted(keys, key=lambda provider: snapshot.lists.get(provider.id, {}).get("at", 0)):
                if deadline - self._clock() < ONE_LIST:
                    complete = False
                    break
                working = self._discover(provider, keys[provider], deadline)
                complete = complete and bool(working)
                if working:
                    self._test_new(provider, working, deadline)
            self._store.execute("SET", FRESH, 1, "EX", FRESH_SECONDS if complete else RETRY_SECONDS)
        finally:
            # The lock outlives the time budget, so nobody else can hold it yet.
            if self._store.execute("GET", LOCK) == token:
                self._store.execute("DEL", LOCK)
        return True

    # -- discovery ---------------------------------------------------------

    def _discover(self, provider: Provider, keys: list[Candidate], deadline: float) -> list[Candidate]:
        """Read the live list with one or two keys and return those that worked. A failure keeps the list we had.

        Two keys are asked because one account can have models blocked. The owner's list is
        enough by itself.
        """
        found: dict[str, Model] = {}
        working: list[Candidate] = []
        for key in keys:
            if working and deadline - self._clock() < ONE_LIST:
                break
            try:
                found.update((model.id, model) for model in self._llm.list_models(provider, key.api_key, LIST_TIMEOUT))
                working.append(key)
            except Refused as problem:
                if problem.reason == "rejected":
                    self._pool.quarantine(key)
                continue
            if key.key_id.startswith("owner-"):
                break
        if not found:
            logger.warning("Kept the last model list of %s: it did not send a new one", provider.name)
            return []
        self._catalog.save(provider, found.values())
        return working

    # -- testing -----------------------------------------------------------

    def _untested(self, provider: Provider, snapshot: Snapshot) -> list[Model]:
        """New models worth a test: only when we have too few, or when one looks better than what we use."""
        fit = [
            model for model in snapshot.listed(provider.id)
            if provider.usable(model) and not snapshot.test(provider.id, model.id) and not snapshot.is_dropped(provider.id, model.id)
        ]
        in_use = snapshot.models(provider, "text")
        if provider.id == "groq":
            fit = [model for model in fit if model.id not in {row.id for row in in_use}]
            if len(in_use) >= ENOUGH:
                return []   # the owner's choice of Groq models stands while it works
        elif len(in_use) >= ENOUGH:
            weakest = min(providers.score(model) for model in in_use)
            fit = [model for model in fit if providers.score(model) > weakest or (model.free and not any(row.free for row in in_use))]
        fit.sort(key=providers.order)
        # Best free and best paid in turn, so that a row of failures on one side cannot hide the other.
        sides = [[model for model in fit if model.free], [model for model in fit if not model.free]]
        return [model for pair in zip(*(side + [None] * (len(fit) - len(side)) for side in sides)) for model in pair if model]

    def _test_new(self, provider: Provider, keys: list[Candidate], deadline: float, limit: int = TESTS_PER_REFRESH) -> str:
        """Test a few new models. Returns "passed", "no_credit" or "" when nothing passed."""
        spent = 0
        result = ""
        for model in self._untested(provider, self._catalog.snapshot())[:2 * limit]:
            if spent >= limit or deadline - self._clock() < 5:
                break
            outcome, ran = self._test(Candidate(keys[0].key_id, keys[0].api_key, provider, model, keys[0].cap), deadline)
            spent += ran
            if outcome in ("bad_key", "no_credit", "limited", "unreachable", "overloaded", "capped"):
                return result or outcome    # says nothing about the model, so ask again another day
            if outcome == "passed":
                result = "passed"
                if len(self._catalog.snapshot().models(provider, "text")) >= ENOUGH:
                    break
        return result

    def _test(self, key: Candidate, deadline: float) -> tuple[str, int]:
        """Run the fixed test once, or twice when the provider refuses our JSON schema."""
        ran = 0
        mode = key.spec.json or "schema"
        took, outcome, value = 0.0, "", None
        for mode in dict.fromkeys((mode, "object")):
            if not self._pool.reserve(key):
                return "capped", ran
            spec = Model.unpack({**key.spec.pack(), "json": mode})
            question = key.provider.request(spec, sample_question(), TEST_TOKENS, 0.2, named_schema(SuggestionOutput))
            started = self._clock()
            outcome, value = self._llm.ask(key, *question, max(1.0, min(TOO_SLOW, deadline - self._clock())))
            took = self._clock() - started
            if outcome != "bad_request" or not key.provider.usable(Model.unpack({**key.spec.pack(), "json": "object"})):
                break
        ran = 0 if outcome in ("model_missing", "bad_request", "denied") else 1     # refused before it cost anything
        if outcome == "unreachable" and took >= TOO_SLOW - 1:
            outcome = "slow"
        if outcome in ("bad_key", "no_credit", "limited", "unreachable", "overloaded"):
            settle(self._pool, key, outcome, value)
            return outcome, ran
        ok = outcome == "ok" and took <= TOO_SLOW and follows_instructions(value)
        self._catalog.record_test(key.provider, key.spec, ok, took * 1000, mode)
        logger.info("Tested %s: %s", field_name(key.provider.id, key.model), "passed" if ok else f"failed ({outcome})")
        return "passed" if ok else "failed", ran

    # -- a new key ---------------------------------------------------------

    def welcome(self, key: Candidate, found: list[Model], budget: float = 30.0) -> str:
        """Add a new key's models, and test one if its provider has none yet. Returns "ready", "no_credit" or "waiting"."""
        try:
            self._catalog.save(key.provider, found, merge=True)
            if self._catalog.snapshot().models(key.provider, "text"):
                return "ready"
            outcome = self._test_new(key.provider, [key], self._clock() + budget, limit=1)
        except StoreError:
            return "waiting"    # the key is saved; the next refresh does the rest
        return {"passed": "ready", "no_credit": "no_credit"}.get(outcome, "waiting")
