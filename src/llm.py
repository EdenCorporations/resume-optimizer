"""Structured chat completions with rotation over providers, keys and models, failover and hard limits."""

from __future__ import annotations

import base64
import copy
import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Sequence, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from config import Settings
from src import models, providers
from src.catalog import Snapshot
from src.keypool import Candidate, KeyPool, SessionPool
from src.providers import Model, Provider, Refused
from src.storage import StoreError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

GATEWAY = Provider()                                    # plain OpenAI-style requests, for the owner's fallback
PRIVATE = {"data_collection": "deny", "zdr": True}      # OpenRouter: only companies that keep nothing
VISION_TOKENS = 3000

MAX_WAIT = 8.0          # longest pause inside one request for a cooling key
VISION_BUDGET = 24.0    # per provider; two of these must fit in one request
MIN_ATTEMPT = 3.0       # do not start a call with less time than this
SESSION_LISTS = 3600     # how long this instance remembers a provider's public model list


@dataclass(frozen=True)
class SessionKey:
    """A visitor's own key, for one request."""

    provider: Provider
    secret: str

    def __repr__(self) -> str:
        return f"SessionKey({self.provider.id!r})"


class LLMError(RuntimeError):
    """Base class. The message is safe to show to a visitor."""

    code = "llm_failed"
    retry_after: int | None = None


class LLMBusy(LLMError):
    code = "busy"

    def __init__(self, retry_after: float | None, own_key: bool = False):
        self.retry_after = max(1, int(retry_after + 0.999)) if retry_after else 30
        super().__init__(
            "Your key has reached its limit for now." if own_key
            else "The shared limit is reached for now. You can wait, or use your own key."
        )


class LLMUnavailable(LLMError):
    code = "unavailable"


class LLMNoKey(LLMUnavailable):
    code = "no_key"


class LLMTooLong(LLMError):
    code = "too_long"


class SessionKeyRejected(LLMError):
    code = "session_key_rejected"


def strict_schema(model: type[BaseModel]) -> dict:
    """Pydantic schema with references inlined and only strict-mode keywords left."""
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            return clean(copy.deepcopy(definitions[node["$ref"].rsplit("/", 1)[-1]]))
        kept = {key: node[key] for key in ("type", "enum", "description") if key in node}
        if "items" in node:
            kept["items"] = clean(node["items"])
        if "anyOf" in node:
            kept["anyOf"] = clean(node["anyOf"])
        if "properties" in node:
            kept["properties"] = {name: clean(value) for name, value in node["properties"].items()}
            kept["required"] = list(node["properties"])
            kept["additionalProperties"] = False
        return kept

    return clean(schema)


def named_schema(model: type[BaseModel]) -> tuple[str, dict]:
    return model.__name__.lower(), strict_schema(model)


def parse_model(schema: type[T], content: str) -> T:
    text = (content or "").strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        text = text[start:end + 1] if 0 <= start < end else text
    return schema.model_validate_json(text)


class LLMClient:
    def __init__(
        self,
        settings: Settings,
        pool: KeyPool,
        http: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        # Called when no lent key can run any model. Returns True when it found one that works.
        self.rescue: Callable[[float], bool] = lambda seconds: False
        self._session_lists: dict[str, tuple[float, list[Model]]] = {}
        self._settings = settings
        self._pool = pool
        self._http = http or httpx.Client()
        self._clock = clock
        self._sleep = sleep

    # -- public API --------------------------------------------------------

    def structured(
        self,
        schema: type[T],
        system: str,
        user: str,
        *,
        max_tokens: int,
        temperature: float = 0.3,
        session_key: SessionKey | None = None,
    ) -> T:
        """Return a validated ``schema`` instance or raise an ``LLMError``."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

        def build(provider: Provider, model: Model) -> tuple[str, dict]:
            return provider.request(model, messages, max_tokens, temperature, named_schema(schema))

        return self._run("text", build, lambda content: parse_model(schema, content), session_key, use_gateway=True)

    def read_images(self, images: Sequence[bytes], session_key: SessionKey | None = None) -> str:
        """Transcribe page images. Raises an ``LLMError`` if no provider can."""
        prompt = (
            "Transcribe all text in these resume pages exactly as written, in reading order. "
            "Put each heading, line and bullet on its own line. Return only the transcription."
        )
        content: list[dict] = [{"type": "text", "text": prompt}]
        for image in images:
            data = base64.b64encode(image).decode()
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}})
        messages = [{"role": "user", "content": content}]

        def accept(text: str) -> str:
            if len(text.strip()) < 40:
                raise ValueError("no text")
            return text.strip()

        if self._settings.openrouter_api_key and not session_key:
            deadline = self._clock() + VISION_BUDGET
            for model in models.openrouter_vision_models():
                if deadline - self._clock() <= MIN_ATTEMPT:
                    break
                text = self._side_call(
                    self._settings.openrouter_base_url, self._settings.openrouter_api_key,
                    {"model": model, "messages": messages, "max_tokens": 3000, "temperature": 0, "provider": PRIVATE},
                    accept, deadline,
                )
                if text is not None:
                    return text

        def build(provider: Provider, model: Model) -> tuple[str, dict]:
            return provider.request(model, messages, VISION_TOKENS, 0, None)

        return self._run("vision", build, accept, session_key, use_gateway=False, budget=VISION_BUDGET)

    def list_models(self, provider: Provider, api_key: str, timeout: float = 10.0) -> list[Model]:
        """The provider's live model list, which also tests the key. Spends no tokens. Raises ``Refused``."""
        custom = provider.id == "groq" and self._settings.groq_base_url != provider.base_url

        def get(url: str, headers: dict) -> httpx.Response:
            if custom:
                url = url.replace(provider.base_url, self._address(provider, api_key))
            return self._http.get(url, headers=headers, timeout=timeout)

        return provider.list_models(get, api_key)

    def ask(self, candidate: Candidate, path: str, payload: dict, timeout: float) -> tuple[str, Any]:
        """One question to one key. Returns ("ok", text) or (what went wrong, seconds to wait)."""
        provider = candidate.provider
        try:
            response = self._http.post(
                self._address(provider, candidate.api_key) + path, json=payload, headers=provider.headers(candidate.api_key), timeout=timeout,
            )
        except httpx.HTTPError as exc:
            logger.warning("%s call failed on %s: %s", provider.name, candidate.model, type(exc).__name__)
            return "unreachable", 0.0
        if response.status_code == 200:
            try:
                body = response.json()
                if isinstance(body, dict) and body.get("error") and not body.get("choices"):
                    code = body["error"].get("code") if isinstance(body["error"], dict) else None
                    response = httpx.Response(code if isinstance(code, int) and 400 <= code < 600 else 502, json=body)
                else:
                    return "ok", provider.read(body)
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                logger.warning("Unusable output from %s", candidate.model)
                return "invalid", 0.0
        problem = provider.problem(response)
        logger.warning("%s returned HTTP %d (%s) on %s", provider.name, response.status_code, problem.code or "no code", candidate.model)
        return problem.kind, problem.delay

    # -- internals ---------------------------------------------------------

    def _address(self, provider: Provider, api_key: str) -> str:
        """The provider's fixed address. GROQ_BASE_URL is for local work and the owner's own key: in
        production a lent key only ever goes to Groq itself."""
        if provider.id == "groq" and (not self._settings.production or api_key == self._settings.groq_api_key):
            return self._settings.groq_base_url
        return provider.base_url

    def _session_models(self, key: SessionKey, kind: str) -> list[Model]:
        """What a visitor's own key may run: the pool's tested models, else the provider's best by score."""
        try:
            snapshot = self._pool.catalog.snapshot()
        except StoreError:
            snapshot = Snapshot(0.0)
        if offers := snapshot.models(key.provider, kind):
            return offers
        until, listed = self._session_lists.get(key.provider.id, (0.0, []))
        if until <= self._clock():
            try:
                listed = [model for model in self.list_models(key.provider, key.secret) if key.provider.usable(model)]
            except Refused as problem:
                if problem.reason == "unreachable":
                    raise LLMUnavailable(f"{key.provider.name} could not be reached. Try again shortly.") from None
                raise SessionKeyRejected(rejected(key.provider)) from None
            listed.sort(key=providers.order)
            self._session_lists[key.provider.id] = (self._clock() + SESSION_LISTS, listed)
        return [model for model in listed if model.kind in (kind, "vision")][:3]

    def _run(self, kind, build, accept, session_key, use_gateway, budget=None):
        settings = self._settings
        deadline = self._clock() + (budget or settings.stage_budget_seconds)
        if session_key:
            pool = SessionPool(session_key.secret, session_key.provider, self._session_models(session_key, kind))
        else:
            pool = self._pool
        attempts = 0
        tried: set[tuple[str, str]] = set()
        down: set[str] = set()
        limits: dict[str, int] = {}
        too_long = limited = rescued = False
        wait: float | None = None

        while attempts < settings.max_attempts and deadline - self._clock() > MIN_ATTEMPT:
            # When a provider is down, its other keys are down too, so they go to the back of the line.
            choice = pool.candidates(kind, settings.max_attempts + len(tried), down)
            wait = choice.wait
            fresh = [c for c in choice.ready if (c.key_id, c.model) not in tried]
            if not fresh:
                # Only a cooling key can still help, and only if it is back soon.
                if wait and wait <= MAX_WAIT and deadline - self._clock() > wait + MIN_ATTEMPT:
                    self._sleep(wait)
                    attempts += 1
                    tried.clear()
                    continue
                if choice.no_models and not rescued and not session_key and kind == "text":
                    rescued = True
                    if self.rescue(deadline - self._clock() - settings.attempt_timeout_seconds):
                        continue
                break
            candidate = fresh[0]
            tried.add((candidate.key_id, candidate.model))
            if not pool.reserve(candidate):
                continue
            attempts += 1
            outcome, value = self._attempt(pool, candidate, build(candidate.provider, candidate.spec), accept, deadline)
            if outcome == "ok":
                return value
            too_long = too_long or outcome == "too_long"
            if outcome == "limited":
                limited = True
                limits[candidate.provider.id] = limits.get(candidate.provider.id, 0) + 1
                if limits[candidate.provider.id] == 3:
                    down.add(candidate.provider.id)     # it is busy all round: keep the last attempts for others
            if outcome in ("unreachable", "overloaded", "error"):
                down.add(candidate.provider.id)
            if session_key and outcome == "bad_key":
                raise SessionKeyRejected(rejected(session_key.provider))
            if session_key and outcome == "no_credit":
                raise LLMUnavailable(f"{session_key.provider.name} says your account has no credit left. Top it up, or clear your key to use the shared ones.")

        if use_gateway and not session_key and settings.gateway_api_key:
            for model in models.gateway_text_models():
                if deadline - self._clock() <= MIN_ATTEMPT:
                    break
                _, payload = build(GATEWAY, Model(model, "text", json="schema" if model in models.JSON_SCHEMA_MODELS else "object"))
                value = self._side_call(
                    settings.gateway_base_url, settings.gateway_api_key, payload, accept, deadline
                )
                if value is not None:
                    return value

        if too_long:
            raise LLMTooLong("This resume and job description are too long for the available rate limits. Try a shorter job description.")
        if wait and (limited or attempts == 0):
            raise LLMBusy(wait, bool(session_key))
        if attempts == 0:
            raise LLMNoKey("No shared key is available right now. You can use your own key for this session.")
        raise LLMUnavailable("The model did not return a usable answer.")

    def _attempt(self, pool, candidate, question, accept, deadline) -> tuple[str, Any]:
        timeout = min(self._settings.attempt_timeout_seconds, max(1.0, deadline - self._clock()))
        outcome, value = self.ask(candidate, *question, timeout)
        if outcome == "ok":
            try:
                return "ok", accept(value)
            except (ValidationError, ValueError):
                logger.warning("Unusable output from %s", candidate.model)
                return "invalid", None
        settle(pool, candidate, outcome, value)
        return outcome, None

    def _side_call(self, base_url, api_key, payload, accept, deadline):
        """One call to a fallback the owner pays for. Returns None on any failure."""
        try:
            response = self._http.post(
                f"{base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=min(self._settings.attempt_timeout_seconds, max(1.0, deadline - self._clock())),
            )
            if response.status_code != 200:
                logger.warning("Fallback model %s returned HTTP %d", payload["model"], response.status_code)
                return None
            return accept(response.json()["choices"][0]["message"]["content"] or "")
        except (httpx.HTTPError, ValidationError, ValueError, KeyError, IndexError, TypeError) as exc:
            logger.warning("Fallback model %s failed: %s", payload["model"], type(exc).__name__)
            return None


def settle(pool: KeyPool | SessionPool, candidate: Candidate, outcome: str, delay: float) -> None:
    """Tell the pool what an error means for this key and this model."""
    if outcome == "bad_key":
        pool.quarantine(candidate)
    elif outcome == "no_credit":
        pool.out_of_credit(candidate)
    elif outcome in ("limited", "overloaded"):
        pool.cool_down(candidate, delay)
    elif outcome == "model_gone":
        pool.model_missing(candidate, decommissioned=True)
    elif outcome == "model_missing":
        pool.model_missing(candidate, decommissioned=False)
    elif outcome == "denied":
        pool.cool_down(candidate, 3600)


def rejected(provider: Provider) -> str:
    return f"{provider.name} rejected your key. Check it, or clear it to go back to the shared keys."
