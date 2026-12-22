"""Structured chat completions with key rotation, failover and hard limits."""

from __future__ import annotations

import base64
import copy
import json
import logging
import re
import time
from typing import Any, Callable, Sequence, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from config import Settings
from src import models
from src.keypool import KeyPool, SessionPool

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

MAX_WAIT = 8.0          # longest pause inside one request for a cooling key
VISION_BUDGET = 24.0    # per provider; two of these must fit in one request
MIN_ATTEMPT = 3.0       # do not start a call with less time than this
_DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?$")
_MISSING = re.compile(r"does not exist|not found|do not have access", re.I)
_RETIRED = re.compile(r"decommissioned|no longer (?:supported|available)|deprecated", re.I)


class LLMError(RuntimeError):
    """Base class. The message is safe to show to a visitor."""

    code = "llm_failed"
    retry_after: int | None = None


class LLMBusy(LLMError):
    code = "busy"

    def __init__(self, retry_after: float | None, own_key: bool = False):
        self.retry_after = max(1, int(retry_after + 0.999)) if retry_after else 30
        super().__init__(
            "Your key has reached its Groq limit for now." if own_key
            else "The shared Groq limit is reached for now. You can wait, or use your own key."
        )


class LLMUnavailable(LLMError):
    code = "unavailable"


class LLMTooLong(LLMError):
    code = "too_long"


class SessionKeyRejected(LLMError):
    code = "session_key_rejected"


def parse_duration(value: str | None) -> float | None:
    """Seconds from ``7``, ``7.66s``, ``2m59.56s`` or ``1h2m3s``."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        match = _DURATION.match(text)
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds, millis = (float(group or 0) for group in match.groups())
    return hours * 3600 + minutes * 60 + seconds + millis / 1000


def retry_delay(response: httpx.Response, message: str) -> float:
    """How long Groq wants this key and model left alone."""
    direct = parse_duration(response.headers.get("retry-after"))
    if direct is not None:
        return direct
    hint = re.search(r"try again in ([\dhms.]+)", message)
    if hint:
        delay = parse_duration(hint.group(1).rstrip("."))
        if delay is not None:
            return delay
    resets = [
        parse_duration(response.headers.get(f"x-ratelimit-reset-{kind}"))
        for kind in ("requests", "tokens")
        if response.headers.get(f"x-ratelimit-remaining-{kind}") == "0"
    ]
    return max([delay for delay in resets if delay is not None], default=30.0)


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


def parse_model(schema: type[T], content: str) -> T:
    text = (content or "").strip()
    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        text = text[start:end + 1] if 0 <= start < end else text
    return schema.model_validate_json(text)


def _error_details(response: httpx.Response) -> tuple[str, str]:
    try:
        error = response.json().get("error") or {}
        if isinstance(error, dict):
            return str(error.get("code") or ""), str(error.get("message") or "")
    except (ValueError, AttributeError):
        pass
    return "", ""


class LLMClient:
    def __init__(
        self,
        settings: Settings,
        pool: KeyPool,
        http: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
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
        session_key: str | None = None,
        prefer: Sequence[str] | None = None,
    ) -> T:
        """Return a validated ``schema`` instance or raise an ``LLMError``."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

        def build(model: str) -> dict:
            return self._payload(model, messages, schema, max_tokens, temperature)

        return self._run(
            list(prefer or models.groq_text_models()),
            build,
            lambda content: parse_model(schema, content),
            session_key,
            use_gateway=True,
        )

    def read_images(self, images: Sequence[bytes], session_key: str | None = None) -> str:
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
                    {"model": model, "messages": messages, "max_tokens": 3000, "temperature": 0},
                    accept, deadline,
                )
                if text is not None:
                    return text

        def build(model: str) -> dict:
            return {
                "model": model, "messages": messages, "max_completion_tokens": 3000,
                "temperature": 0, **models.reasoning_params(model),
            }

        return self._run(
            models.groq_vision_models(), build, accept, session_key, use_gateway=False, budget=VISION_BUDGET
        )

    def check_key(self, api_key: str) -> tuple[bool, str]:
        """Test a key without spending tokens. Returns (accepted, reason)."""
        try:
            response = self._http.get(
                f"{self._settings.groq_base_url}/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=10.0,
            )
        except httpx.HTTPError:
            return False, "unreachable"
        if response.status_code in (401, 403):
            return False, "rejected"
        if response.status_code != 200:
            return False, "unreachable"
        try:
            available = {row.get("id") for row in response.json().get("data", [])}
        except (ValueError, AttributeError):
            return False, "unreachable"
        return (True, "") if available & set(models.groq_text_models()) else (False, "no_models")

    # -- internals ---------------------------------------------------------

    def _payload(self, model, messages, schema, max_tokens, temperature) -> dict:
        payload = {
            "model": model,
            "messages": messages,
            "max_completion_tokens": max_tokens,
            "temperature": temperature,
            **models.reasoning_params(model),
        }
        shape = strict_schema(schema)
        if model in models.JSON_SCHEMA_MODELS:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__.lower(), "strict": True, "schema": shape},
            }
        else:
            payload["response_format"] = {"type": "json_object"}
            hint = "\n\nReply with one JSON object that matches this JSON schema:\n" + json.dumps(shape)
            payload["messages"] = [{**messages[0], "content": messages[0]["content"] + hint}, *messages[1:]]
        return payload

    def _run(self, model_ids, build, accept, session_key, use_gateway, budget=None):
        settings = self._settings
        pool = SessionPool(session_key) if session_key else self._pool
        deadline = self._clock() + (budget or settings.stage_budget_seconds)
        attempts = 0
        tried: set[tuple[str, str]] = set()
        too_long = limited = False
        wait: float | None = None

        while attempts < settings.max_attempts and deadline - self._clock() > MIN_ATTEMPT:
            ready, wait = pool.candidates(model_ids, settings.max_attempts + len(tried))
            fresh = [c for c in ready if (c.key_id, c.model) not in tried]
            if not fresh:
                # Only a cooling key can still help, and only if it is back soon.
                if wait and wait <= MAX_WAIT and deadline - self._clock() > wait + MIN_ATTEMPT:
                    self._sleep(wait)
                    attempts += 1
                    tried.clear()
                    continue
                break
            candidate = fresh[0]
            tried.add((candidate.key_id, candidate.model))
            attempts += 1
            outcome, value = self._attempt(pool, candidate, build(candidate.model), accept, deadline)
            if outcome == "ok":
                return value
            too_long = too_long or outcome == "too_long"
            limited = limited or outcome == "limited"
            if session_key and getattr(pool, "rejected", False):
                raise SessionKeyRejected("Groq rejected your key. Check it, or clear it to go back to the shared key.")

        if use_gateway and not session_key and settings.gateway_api_key:
            for model in models.gateway_text_models():
                if deadline - self._clock() <= MIN_ATTEMPT:
                    break
                payload = build(model)
                payload["max_tokens"] = payload.pop("max_completion_tokens")
                for groq_only in ("reasoning_effort", "include_reasoning"):
                    payload.pop(groq_only, None)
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
            raise LLMUnavailable("No Groq key is available right now. You can use your own key for this session.")
        raise LLMUnavailable("The model did not return a usable answer.")

    def _attempt(self, pool, candidate, payload, accept, deadline) -> tuple[str, Any]:
        timeout = min(self._settings.attempt_timeout_seconds, max(1.0, deadline - self._clock()))
        try:
            response = self._http.post(
                f"{self._settings.groq_base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {candidate.api_key}"},
                timeout=timeout,
            )
        except httpx.HTTPError as exc:
            logger.warning("Groq call failed on %s: %s", candidate.model, type(exc).__name__)
            return "error", None

        status = response.status_code
        if status == 200:
            try:
                return "ok", accept(response.json()["choices"][0]["message"]["content"] or "")
            except (ValidationError, ValueError, KeyError, IndexError, TypeError):
                logger.warning("Unusable output from %s", candidate.model)
                return "invalid", None

        code, message = _error_details(response)
        logger.warning("Groq returned HTTP %d (%s) on %s", status, code or "no code", candidate.model)
        if status == 401 or code == "organization_restricted":
            pool.quarantine(candidate)
        elif status == 429:
            pool.cool_down(candidate, retry_delay(response, message))
            return "limited", None
        elif status == 413:
            return "too_long", None
        elif code == "model_decommissioned" or (status in (400, 404, 410) and _RETIRED.search(message)):
            pool.model_missing(candidate, decommissioned=True)
        elif status == 404 or code == "model_not_found" or (status == 400 and _MISSING.search(message)):
            pool.model_missing(candidate, decommissioned=False)
        elif status == 403:
            pool.cool_down(candidate, 3600)
        elif status >= 498:
            pool.cool_down(candidate, retry_delay(response, message) if "retry-after" in response.headers else 10)
        return "error", None

    def _side_call(self, base_url, api_key, payload, accept, deadline):
        """One call to a non-Groq provider. Returns None on any failure."""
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
