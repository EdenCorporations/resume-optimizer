"""Every model provider the app can talk to, one adapter each.

An adapter knows a provider's fixed address, what its keys look like, how to list its
models and ask one a question, and what its errors mean. It holds no state and never sees
more than one key at a time. Nothing here can be pointed at another address by a visitor.

Facts were read in each provider's official documentation on 2026-12-22; the links are
beside them. Mistral is left out because its documentation does not say what its keys look
like, so a key could not be recognised without guessing.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Iterable

import httpx

from src import models

CHECKED = "2026-12-22"

# Dollars per million tokens, in and out. Dearer models are never run on a lent key.
MAX_PRICE = (0.50, 2.00)
MIN_CONTEXT = 16_000    # a long resume, a job description and the answer
MIN_OUTPUT = 2_600      # the longest answer any stage asks for
FREE = (0.0, 0.0)

Get = Callable[..., httpx.Response]


@dataclass(frozen=True)
class Model:
    id: str
    kind: str = "unknown"        # text, vision (reads text and images), audio, embedding, moderation, image, unknown
    context: int | None = None
    max_output: int | None = None
    json: str | None = None      # "schema", "object" or None when the provider does not say
    price: tuple[float, float] | None = None
    preview: bool = False
    reasoning: bool = False      # the provider says how much it thinks can be set

    @property
    def free(self) -> bool:
        return self.price == FREE

    def pack(self) -> dict:
        return {name: value for name, value in asdict(self).items() if value not in (None, False)}

    @classmethod
    def unpack(cls, row: dict) -> "Model":
        known = {name: row[name] for name in cls.__dataclass_fields__ if name in row}
        if known.get("price") is not None:
            known["price"] = tuple(known["price"])
        return cls(**known)


@dataclass(frozen=True)
class DataUse:
    """What happens to the prompts sent with a key like the ones people are likely to lend."""

    ok: bool            # False when prompts may be used for training or read by people, or when that is unclear
    tier: str
    summary: str        # shown on the lend page
    review: str         # what the provider says about people reading prompts
    source: str
    checked: str = CHECKED


@dataclass(frozen=True)
class Problem:
    """What an error means for the key and the model that were used."""

    kind: str           # bad_key, no_credit, limited, model_gone, model_missing, denied, too_long, overloaded, bad_request, error
    delay: float = 0.0
    code: str = ""


class Refused(Exception):
    """A provider would not list its models."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason    # rejected, denied, unreachable or wrong_kind


# -- what kind of model is this? -------------------------------------------

_NAMES = [
    ("audio", r"whisper|(?:^|[-/_])tts|speech|audio|transcri|voice|realtime|orpheus|canopy|lyria"),
    ("embedding", r"embed|(?:^|[-/_])bge|(?:^|[-/_])e5-|gte-|rerank|retriev"),
    ("moderation", r"guard|moderat|safeguard|shield|safety"),
    ("image", r"dall-?e|(?:^|[-/_])flux|diffusion|sdxl|imagen|image|video|(?:^|[-/_])veo|sora|kling|seedance"),
]
# Chat families we are sure of. A name that matches nothing stays unknown, and unknown is never used.
_CHAT = re.compile(
    r"(?:^|/)(?:gpt-oss-\d+b|gpt-[4-9](?:\.\d+)?(?:-(?:mini|nano|luna))?(?:-|$)|claude-(?:haiku|sonnet|opus)-|gemini-\d|"
    r"gemma-?[3-9]|llama-?[3-9]|qwen-?[3-9]|glm-[4-9]|minimax-m\d|deepseek-v\d|kimi-k\d|mistral-(?:small|medium|large)|"
    r"ministral|nemotron-\d|inkling-\d|muse-spark)", re.I,
)
_SEES = re.compile(r"[-_](?:vl|vision)(?:[-_:]|$)", re.I)
_NOT_CHAT = re.compile(r"(?:^|[-_/])(?:base|coder|math|router|auto)(?:[-_:]|$)", re.I)
_ID = re.compile(r"[\w@.:+-]+(?:/[\w@.:+-]+)*")


def classify(model_id: str, inputs: Iterable[str] | None = None, outputs: Iterable[str] | None = None) -> str:
    """The kind of a model: from what the provider says it reads and writes, else from its name."""
    named = next((kind for kind, pattern in _NAMES if re.search(pattern, model_id, re.I)), "")
    if outputs is not None:
        out, into = set(outputs), set(inputs or ())
        if "image" in out or "video" in out:
            return "image"
        if "embeddings" in out or "embedding" in out:
            return "embedding"
        if "audio" in out or "speech" in out:
            return "audio"
        if "text" not in out or "text" not in into:
            return "audio" if "audio" in into else "unknown"
        if named in ("moderation", "embedding"):
            return named    # it writes text, but only a verdict or a ranking
        return "vision" if "image" in into else "text"
    if named:
        return named
    if not _CHAT.search(model_id) or _NOT_CHAT.search(model_id):
        return "unknown"
    return "vision" if _SEES.search(model_id) else "text"


# -- which model is best? --------------------------------------------------

# Preferred families, best first. They were chosen for careful line editing at a low price.
_FAMILIES = [
    (60, r"gpt-oss-120b|gpt-\d+(?:\.\d+)?-luna|claude-haiku-[5-9]"),
    (45, r"gpt-oss-20b|gemini-[\d.]+-flash|glm-[5-9]|minimax-m[3-9]|qwen-?[3-9](?:\.\d+)?-(?:2[7-9]|[3-9]\d|\d{3})b|deepseek-v[4-9]|inkling-[2-9]"),
    (25, r"qwen|gemma|nemotron|mistral|ministral|llama|glm|bonsai|kimi"),
]


def score(model: Model, milliseconds: float | None = None) -> float:
    """0 to 100. Family up to 60, JSON schema 15, room for long resumes 5, not a preview 5, speed up to 15."""
    family = next((points for points, pattern in _FAMILIES if re.search(pattern, model.id, re.I)), 5)
    speed = 0.0 if milliseconds is None else 15 * max(0.0, 1 - milliseconds / 20_000)
    return round(family + 15 * (model.json == "schema") + 5 * ((model.context or 0) >= 60_000) + 5 * (not model.preview) + speed, 1)


def order(model: Model, milliseconds: float | None = None) -> tuple:
    """Sort key: free models, then the best score, then the lower price."""
    return not model.free, -score(model, milliseconds), sum(model.price or FREE), model.id


# -- helpers for reading replies -------------------------------------------

_DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m(?!s))?(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?$")
_MISSING = re.compile(r"does not exist|not found|do not have access|invalid model|unknown model", re.I)
_RETIRED = re.compile(r"decommissioned|no longer (?:supported|available)|deprecated|has been retired", re.I)
_LONG = re.compile(r"context.{0,20}(?:length|window|limit)|too (?:long|large|many tokens)|maximum context", re.I)
_CREDIT = re.compile(r"credit balance|insufficient (?:credit|quota|balance|funds)|out of credit|spend(?:ing)? limit|usage limits|key limit exceeded|billing", re.I)
_CREDIT_CODES = re.compile(r"insufficient_quota|credit_balance|spend_limit|usage_limit|blocked_api_access|billing", re.I)


def parse_duration(value: str | None) -> float | None:
    """Seconds from ``7``, ``7.66s``, ``2m59.56s``, ``1h2m3s`` or an HTTP date."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        match = _DURATION.match(text)
    if match and any(match.groups()):
        hours, minutes, seconds, millis = (float(group or 0) for group in match.groups())
        return hours * 3600 + minutes * 60 + seconds + millis / 1000
    try:
        return max(0.0, (parsedate_to_datetime(text) - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


def retry_delay(response: httpx.Response, message: str) -> float:
    """How long the provider wants this key and model left alone."""
    direct = parse_duration(response.headers.get("retry-after"))
    if direct is not None:
        return direct
    hint = re.search(r"try again in ([\dhms.]+)", message)
    if hint and (delay := parse_duration(hint.group(1).rstrip("."))) is not None:
        return delay
    resets = [
        parse_duration(response.headers.get(f"x-ratelimit-reset-{kind}"))
        for kind in ("requests", "tokens") if response.headers.get(f"x-ratelimit-remaining-{kind}") == "0"
    ]
    return max([delay for delay in resets if delay is not None], default=30.0)


def _error(response: httpx.Response) -> dict:
    """The error object, with every field as text. Providers disagree about where they put it."""
    try:
        body = response.json()
    except ValueError:
        return {}
    if isinstance(body, list) and body:
        body = body[0]
    if not isinstance(body, dict):
        return {}
    error = body.get("error")
    if isinstance(error, str):
        return {"message": error}
    if not isinstance(error, dict):
        error = body
    return {name: value for name, value in error.items() if name in ("code", "type", "message", "status", "details", "metadata")}


def plain_code(value: Any) -> str:
    """An error code that is safe to log: it can never carry a key or a sentence."""
    text = str(value or "")
    return text if re.fullmatch(r"[A-Za-z][A-Za-z_.-]{0,40}|\d{3,5}", text) else ""


def _number(value: Any) -> int | None:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def _gone(date: Any) -> bool:
    """True when a shutdown date is within two days or past."""
    if not isinstance(date, str) or not date:
        return False
    try:
        when = datetime.fromisoformat(date.replace("Z", "+00:00"))
    except ValueError:
        return False
    when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return (when - datetime.now(timezone.utc)).total_seconds() < 2 * 86400


# -- adapters --------------------------------------------------------------


class Provider:
    """The OpenAI-style API most providers share. Subclasses change what differs."""

    id = name = base_url = ""
    key_pattern: re.Pattern = re.compile(r"(?!)")
    key_hint = ""               # how a person can recognise the key
    keys_url = terms_url = docs_url = ""
    terms_note = ""             # what the provider's rules say about lending keys
    bills = True                # False when an ordinary account is on a free plan
    cost_note = ""
    data = DataUse(False, "", "", "", "")
    prices: dict[str, tuple[float, float]] = {}   # used when the model list has no prices
    limit_name = "max_tokens"

    # -- talking to it --

    def headers(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"}

    def list_models(self, get: Get, key: str) -> list[Model]:
        """The provider's live list, for this key. Raises ``Refused``."""
        rows = self._rows(self._ask(get, "/models", key))
        return self._read(rows)

    def request(self, model: Model, messages: list[dict], max_tokens: int, temperature: float, schema: tuple[str, dict] | None) -> tuple[str, dict]:
        """The path and body of one question. ``schema`` is a name and a strict JSON schema."""
        payload = {"model": model.id, "messages": messages, self.limit_name: max_tokens, **self.extras(model, temperature)}
        if schema:
            name, shape = schema
            if model.json == "schema":
                payload["response_format"] = {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": shape}}
            else:
                payload["response_format"] = {"type": "json_object"}
                payload["messages"] = _with_schema_in_words(messages, shape)
        return "/chat/completions", payload

    def extras(self, model: Model, temperature: float) -> dict:
        return {"temperature": temperature}

    def read(self, body: dict) -> str:
        return body["choices"][0]["message"]["content"] or ""

    def problem(self, response: httpx.Response) -> Problem:
        error = _error(response)
        message = str(error.get("message") or "")
        code = plain_code(error.get("code")) or plain_code(error.get("type")) or plain_code(error.get("status"))
        kind = self.kind_of(response.status_code, code, str(error.get("type") or ""), message, error)
        delay = self.delay(response, message, error) if kind in ("limited", "overloaded") else 0.0
        return Problem(kind, delay, code)

    def kind_of(self, status: int, code: str, type_: str, message: str, error: dict) -> str:
        if status == 401:
            return "bad_key"
        if status == 402 or _CREDIT_CODES.search(f"{code} {type_}") or (status in (400, 403) and _CREDIT.search(message)):
            return "no_credit"
        if status == 429:
            return "limited"
        if status == 413:
            return "too_long"
        if code == "model_decommissioned" or status == 410 or (status in (400, 404) and _RETIRED.search(message)):
            return "model_gone"
        if status == 404 or code in ("model_not_found", "invalid_model") or (status == 400 and _MISSING.search(message)):
            return "model_missing"
        if status == 400 and (_LONG.search(message) or "context_length" in code):
            return "too_long"
        if status == 403:
            return "denied"
        if status >= 498:
            return "overloaded"
        return "bad_request" if status in (400, 422) else "error"

    def delay(self, response: httpx.Response, message: str, error: dict) -> float:
        if response.status_code == 429 or "retry-after" in response.headers:
            return retry_delay(response, message)
        return 10.0

    # -- reading its model list --

    def describe(self, row: dict) -> Model | None:
        """One row of the list. None leaves it out."""
        return Model(row["id"], classify(row["id"]), price=self.prices.get(row["id"]))

    def _ask(self, get: Get, path: str, key: str) -> Any:
        try:
            response = get(path if path.startswith("https://") else self.base_url + path, headers=self.headers(key) if key else {})
        except httpx.HTTPError:
            raise Refused("unreachable") from None
        if response.status_code in (400, 401) and self.problem(response).kind == "bad_key":
            raise Refused("rejected")
        if response.status_code == 403:
            raise Refused("denied")     # could be a missing permission or a block that passes, so not proof of a bad key
        if response.status_code != 200:
            raise Refused("unreachable")
        try:
            return response.json()
        except ValueError:
            raise Refused("unreachable") from None

    @staticmethod
    def _rows(body: Any) -> list[dict]:
        rows = body.get("data", body.get("models")) if isinstance(body, dict) else body
        if not isinstance(rows, list):
            raise Refused("unreachable")
        return [row for row in rows if isinstance(row, dict)]

    def _read(self, rows: list[dict]) -> list[Model]:
        out = []
        for row in rows:
            if not isinstance(row.get("id"), str) or len(row["id"]) > 120 or not _ID.fullmatch(row["id"]):
                continue
            try:
                model = self.describe(row)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue    # one odd row must not hide the others
            if model:
                out.append(model)
        return out

    # -- choosing --

    def usable(self, model: Model) -> bool:
        """Fit for our work, and cheap enough to run on somebody else's account."""
        if model.kind not in ("text", "vision") or (model.context or MIN_CONTEXT) < MIN_CONTEXT or (model.max_output or MIN_OUTPUT) < MIN_OUTPUT:
            return False
        if self.bills:
            return model.price is not None and model.price[0] <= MAX_PRICE[0] and model.price[1] <= MAX_PRICE[1]
        return True


def _with_schema_in_words(messages: list[dict], shape: dict) -> list[dict]:
    hint = "\n\nReply with one JSON object that matches this JSON schema:\n" + json.dumps(shape)
    return [{**messages[0], "content": messages[0]["content"] + hint}, *messages[1:]]


class Groq(Provider):
    id, name = "groq", "Groq"
    base_url = "https://api.groq.com/openai/v1"
    key_pattern = re.compile(r"gsk_[A-Za-z0-9]{40,80}")
    key_hint = "gsk_"
    keys_url = "https://console.groq.com/keys"
    terms_url = "https://console.groq.com/docs/legal/services-agreement"
    docs_url = "https://console.groq.com/docs/api-reference"
    terms_note = "Its rules forbid leasing out access to an account, and getting past its limits by spreading use over several organizations."
    bills = False
    cost_note = "Nothing on the free plan. If you have upgraded to a paid plan, requests are billed to you."
    data = DataUse(
        True, "Free plan", "Not used for training. Prompts are not kept by default; some may be logged for up to 30 days to fix faults or look into abuse.",
        "Not mentioned in its documentation.", "https://console.groq.com/docs/your-data",
    )
    limit_name = "max_completion_tokens"

    def describe(self, row):
        if row.get("active") is False or row["id"] in models.GROQ_RETIRED:
            return None
        kind = "vision" if row["id"] in models.GROQ_VISION_DEFAULT else classify(row["id"])
        return Model(
            row["id"], kind, _number(row.get("context_window")), _number(row.get("max_completion_tokens")),
            "schema" if row["id"] in models.JSON_SCHEMA_MODELS else "object",
        )

    def extras(self, model, temperature):
        return {"temperature": temperature, **models.reasoning_params(model.id)}

    def kind_of(self, status, code, type_, message, error):
        return "bad_key" if code == "organization_restricted" else super().kind_of(status, code, type_, message, error)


class OpenRouter(Provider):
    id, name = "openrouter", "OpenRouter"
    base_url = "https://openrouter.ai/api/v1"
    key_pattern = re.compile(r"sk-or-v1-[0-9a-f]{64}")
    key_hint = "sk-or-v1-"
    keys_url = "https://openrouter.ai/keys"
    terms_url = "https://openrouter.ai/terms"
    docs_url = "https://openrouter.ai/docs/api_reference/overview"
    terms_note = "Its rules forbid passing on the access you were given, and reselling it."
    cost_note = "Free models are tried first. Others spend your prepaid credit."
    data = DataUse(
        True, "Any account", "Every request asks for companies that keep nothing and do not train on prompts, and is refused if there are none. Turn off prompt logging in your own OpenRouter settings.",
        "Prompts are kept only if you turn on logging, or for suspected child abuse. A sample is sorted into topics, without names.", "https://openrouter.ai/docs/guides/routing/provider-selection",
    )
    # Applied to every request, so a resume can only reach companies that keep nothing.
    ROUTING = {"data_collection": "deny", "zdr": True, "require_parameters": True, "max_price": {"prompt": MAX_PRICE[0], "completion": MAX_PRICE[1]}}

    def list_models(self, get, key):
        # The list is public, so the key is checked on its own.
        about = self._ask(get, "/key", key)
        about = about.get("data") if isinstance(about, dict) else None
        if not isinstance(about, dict):
            raise Refused("unreachable")
        if about.get("is_management_key") or about.get("is_provisioning_key"):
            raise Refused("wrong_kind")
        return super().list_models(get, key)

    def describe(self, row):
        shape = row["architecture"]
        price = tuple(float(row["pricing"][side]) * 1_000_000 for side in ("prompt", "completion"))
        if min(price) < 0 or _gone(row.get("expiration_date")):
            return None     # -1 means the price varies: it is a router, not a model
        top, can = row.get("top_provider") or {}, row.get("supported_parameters") or []
        return Model(
            row["id"], classify(row["id"], shape.get("input_modalities"), shape.get("output_modalities")),
            _number(row.get("context_length")), _number(top.get("max_completion_tokens")),
            "schema" if "structured_outputs" in can else "object" if "response_format" in can else None,
            (round(price[0], 4), round(price[1], 4)), reasoning="reasoning" in can,
        )

    def usable(self, model):
        return super().usable(model) and model.json == "schema"

    def extras(self, model, temperature):
        return {"provider": self.ROUTING, **({"reasoning": {"effort": "low"}} if model.reasoning else {})}

    def delay(self, response, message, error):
        reset = response.headers.get("x-ratelimit-reset", "")
        if "retry-after" not in response.headers and re.fullmatch(r"\d{13}", reset):
            return max(1.0, int(reset) / 1000 - datetime.now(timezone.utc).timestamp())
        return super().delay(response, message, error)


class Gemini(Provider):
    id, name = "gemini", "Google Gemini"
    base_url = "https://generativelanguage.googleapis.com/v1beta"
    # AIza is in Google's documentation. AQ. is what AI Studio has issued since May 2026, but only Google's forum shows it.
    key_pattern = re.compile(r"AIza[\w-]{35}|AQ\.[\w-]{20,200}")
    key_hint = "AIza or AQ."
    keys_url = "https://aistudio.google.com/apikey"
    terms_url = "https://aistudio.google.com/docs/terms"
    docs_url = "https://aistudio.google.com/api-reference/generate-content"
    terms_note = "Its rules say to keep keys confidential and not to let others use the API through you."
    cost_note = "Billed only if your Google Cloud project has billing turned on."
    data = DataUse(
        False, "Free plan", "On the free plan Google uses prompts to improve its products, people may read them, and it asks for no personal information.",
        "Yes, on the free plan.", "https://aistudio.google.com/docs/terms",
    )
    prices = {"gemini-2.5-flash-lite": (0.10, 0.40), "gemini-3.1-flash-lite": (0.25, 1.50)}

    def headers(self, key):
        return {"x-goog-api-key": key}

    def list_models(self, get, key):
        return self._read([
            {**row, "id": str(row.get("name", "")).removeprefix("models/")} for row in self._rows(self._ask(get, "/models?pageSize=1000", key))
        ])

    def describe(self, row):
        if "generateContent" not in (row.get("supportedGenerationMethods") or []):
            return Model(row["id"], "embedding" if "embed" in row["id"] else "unknown")
        kind = classify(row["id"])
        return Model(
            row["id"], "vision" if kind == "text" and row["id"].startswith("gemini-") else kind, _number(row.get("inputTokenLimit")),
            _number(row.get("outputTokenLimit")), "schema", self.prices.get(row["id"]), "preview" in row["id"] or "-exp" in row["id"], bool(row.get("thinking")),
        )

    def request(self, model, messages, max_tokens, temperature, schema):
        config: dict = {"maxOutputTokens": max_tokens}
        if schema:
            config["responseFormat"] = {"text": {"mimeType": "APPLICATION_JSON", "schema": schema[1]}}
        if model.reasoning:
            config["thinkingConfig"] = {"thinkingBudget": 0} if model.id.startswith("gemini-2.5") else {"thinkingLevel": "LOW"}
        payload = {
            "contents": [{"role": "user", "parts": self._parts(row["content"])} for row in messages if row["role"] == "user"],
            "generationConfig": config,
        }
        if system := "\n\n".join(row["content"] for row in messages if row["role"] == "system"):
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        return f"/models/{model.id}:generateContent", payload

    @staticmethod
    def _parts(content):
        if isinstance(content, str):
            return [{"text": content}]
        return [
            {"text": part["text"]} if part["type"] == "text" else {"inlineData": {"mimeType": "image/jpeg", "data": part["image_url"]["url"].split(",", 1)[1]}}
            for part in content
        ]

    def read(self, body):
        return "".join(part.get("text", "") for part in body["candidates"][0]["content"]["parts"] if not part.get("thought"))

    def kind_of(self, status, code, type_, message, error):
        details = [row for row in error.get("details") or [] if isinstance(row, dict)]
        if any(row.get("reason") == "API_KEY_INVALID" for row in details):
            return "bad_key"
        return super().kind_of(status, code, type_, message, error)

    def delay(self, response, message, error):
        hints = [parse_duration(row.get("retryDelay")) for row in error.get("details") or [] if isinstance(row, dict)]
        return next((delay for delay in hints if delay), None) or super().delay(response, message, error)


class Cerebras(Provider):
    id, name = "cerebras", "Cerebras"
    base_url = "https://api.cerebras.ai/v1"
    PUBLIC_LIST = "https://api.cerebras.ai/public/v1/models"
    key_pattern = re.compile(r"csk-[A-Za-z0-9]{20,100}")
    key_hint = "csk-"
    keys_url = "https://cloud.cerebras.ai"
    terms_url = "https://www.cerebras.ai/terms-of-service"
    docs_url = "https://inference-docs.cerebras.ai/api-reference/chat-completions"
    terms_note = "Its rules forbid transferring API keys without its written consent."
    cost_note = "Uses your trial credit, then stops. After that it spends only credit you have bought."
    data = DataUse(
        True, "Trial and paid", "Not used for training, and prompts and answers are not kept.",
        "Not mentioned in its documentation.", "https://www.cerebras.ai/privacy-policy",
    )
    limit_name = "max_completion_tokens"

    def list_models(self, get, key):
        # The key's own list has only names. The public one has the details, and never sees the key.
        mine = {row.get("id") for row in self._rows(self._ask(get, "/models", key))}
        return [model for model in self._read(self._rows(self._ask(get, self.PUBLIC_LIST, ""))) if model.id in mine]

    def describe(self, row):
        if row.get("deprecated"):
            return None
        can, limits = row.get("capabilities") or {}, row.get("limits") or {}
        out = {"text"} if "text" in str((row.get("architecture") or {}).get("modality") or "") else None
        price = tuple(round(float(row["pricing"][side]) * 1_000_000, 4) for side in ("prompt", "completion"))
        return Model(
            row["id"], classify(row["id"], {"text", "image"} if can.get("vision") else {"text"}, out), _number(limits.get("max_context_length")),
            _number(limits.get("max_completion_tokens")), "schema" if can.get("structured_outputs") else "object" if can.get("json_mode") else None,
            price, bool(row.get("preview")), bool(can.get("reasoning")),
        )

    def extras(self, model, temperature):
        return {"temperature": temperature, **({"reasoning_effort": "low"} if model.reasoning else {})}


class Together(Provider):
    id, name = "together", "Together AI"
    base_url = "https://api.together.ai/v1"
    key_pattern = re.compile(r"tgp_v1_[\w-]{20,120}")
    key_hint = "tgp_v1_"
    keys_url = "https://api.together.ai/settings/projects/~current/api-keys"
    terms_url = "https://www.together.ai/terms-of-service"
    docs_url = "https://docs.together.ai/reference/chat-completions"
    terms_note = "Its rules forbid transferring, leasing or reselling the service, and sending sensitive personal data such as birth dates."
    cost_note = "Spends your prepaid credit."
    data = DataUse(
        False, "Prepaid", "New accounts keep nothing, but older accounts may store prompts for product improvements, and a key does not show which it is.",
        "Not mentioned in its documentation.", "https://docs.together.ai/docs/administration/privacy",
    )
    # The list has prices without units, so these come from the documentation's price table.
    prices = {
        "Prism-ML/Ternary-Bonsai-27B": FREE, "zai-org/GLM-5.3-Flash": (0.15, 0.50), "MiniMaxAI/MiniMax-M3.1-Flash": (0.15, 0.60), "Qwen/Qwen3.5-9B": (0.17, 0.25),
    }
    KINDS = {"chat": "text", "image": "image", "video": "image", "audio": "audio", "transcribe": "audio", "embedding": "embedding", "rerank": "embedding", "moderation": "moderation"}

    def describe(self, row):
        kind = self.KINDS.get(row.get("type"), "unknown")
        if kind == "text" and classify(row["id"]) == "moderation":
            kind = "moderation"
        listed = row["id"] in self.prices
        return Model(row["id"], kind, _number(row.get("context_length")), None, "schema" if listed else None, self.prices.get(row["id"]))

    def request(self, model, messages, max_tokens, temperature, schema):
        path, payload = super().request(model, messages, max_tokens, temperature, schema)
        if schema and model.json == "schema":   # the documentation asks for the schema in the prompt as well
            payload["messages"] = _with_schema_in_words(messages, schema[1])
        return path, payload


class OpenAI(Provider):
    id, name = "openai", "OpenAI"
    base_url = "https://api.openai.com/v1"
    # Several companies issue keys that are just "sk-" and random characters. Only OpenAI's own marks are
    # accepted, so that another company's key is never sent to OpenAI.
    key_pattern = re.compile(r"sk-(?:proj|svcacct)-[\w-]{20,250}|sk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}")
    key_hint = "sk-proj- or sk-svcacct-"
    keys_url = "https://platform.openai.com/api-keys"
    terms_url = "https://openai.com/policies/services-agreement/"
    docs_url = "https://developers.openai.com/api/reference"
    terms_note = "Its rules forbid transferring API keys to anyone else."
    cost_note = "Every request is billed to you."
    data = DataUse(
        True, "Paid", "Not used for training unless you have turned on data sharing. We cannot see that setting, so do not lend a key from a project that shares data. Kept for up to 30 days to look for abuse.",
        "Only content flagged as abuse.", "https://developers.openai.com/api/docs/guides/your-data",
    )
    # The list has no prices. A model that is not here is not used, because we cannot tell what it would cost.
    prices = {"gpt-6-luna": (0.10, 0.50), "gpt-5.6-luna": (0.20, 1.20)}
    limit_name = "max_completion_tokens"

    def describe(self, row):
        if _gone(row.get("shutdown_date")):
            return None
        known = row["id"] in self.prices
        return Model(row["id"], classify(row["id"]), 272_000 if known else None, None, "schema" if known else None, self.prices.get(row["id"]))

    def extras(self, model, temperature):
        return {"store": False, "reasoning_effort": "none"}


class Anthropic(Provider):
    id, name = "anthropic", "Anthropic"
    base_url = "https://api.anthropic.com/v1"
    key_pattern = re.compile(r"sk-ant-(?!admin|api01|oat)[\w-]{20,250}")
    key_hint = "sk-ant-"
    keys_url = "https://platform.claude.com/keys/api-keys"
    terms_url = "https://www.anthropic.com/legal/commercial-terms"
    docs_url = "https://platform.claude.com/docs/en/api/messages"
    terms_note = "It tells customers not to share keys, and its rules forbid reselling access or giving it in ways it has not authorised."
    cost_note = "Every request is billed to you."
    data = DataUse(
        True, "Paid", "Not used for training. Deleted within 30 days, or kept for up to 2 years if flagged as abuse.",
        "Only content flagged as abuse.", "https://platform.claude.com/docs/en/manage-claude/api-and-data-retention",
    )
    prices = {"claude-haiku-5-5": (0.10, 0.50)}

    def headers(self, key):
        return {"Authorization": f"Bearer {key}", "anthropic-version": "2026-10-21"}

    def list_models(self, get, key):
        return self._read(self._rows(self._ask(get, "/models?limit=1000", key)))

    def describe(self, row):
        if row.get("lifecycle") == "retired" or _gone(row.get("retires_at")):
            return None
        can = row.get("capabilities") or {}
        able = lambda name: bool((can.get(name) or {}).get("supported"))
        kind = "vision" if classify(row["id"]) == "text" and able("image_input") else classify(row["id"])
        off = ((can.get("thinking") or {}).get("types") or {}).get("disabled") or {}
        return Model(
            row["id"], kind, _number(row.get("max_input_tokens")), _number(row.get("max_tokens")), "schema" if able("structured_outputs") else None,
            self.prices.get(row["id"]), reasoning=bool(off.get("supported")),
        )

    def usable(self, model):
        return super().usable(model) and model.json == "schema"

    def request(self, model, messages, max_tokens, temperature, schema):
        payload = {
            "model": model.id, "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": self._content(row["content"])} for row in messages if row["role"] == "user"],
        }
        if system := "\n\n".join(row["content"] for row in messages if row["role"] == "system"):
            payload["system"] = system
        if schema:
            payload["output_config"] = {"format": {"type": "json_schema", "schema": schema[1]}}
        if model.reasoning:
            payload["thinking"] = {"type": "disabled"}
        return "/messages", payload

    @staticmethod
    def _content(content):
        if isinstance(content, str):
            return content
        return [
            part if part["type"] == "text"
            else {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": part["image_url"]["url"].split(",", 1)[1]}}
            for part in content
        ]

    def read(self, body):
        if body.get("stop_reason") != "end_turn":
            raise ValueError("The answer is cut short")
        return "".join(part["text"] for part in body["content"] if part.get("type") == "text")


ALL: tuple[Provider, ...] = (Groq(), OpenRouter(), Gemini(), Cerebras(), Together(), OpenAI(), Anthropic())
BY_ID: dict[str, Provider] = {provider.id: provider for provider in ALL}
# Off by default: a likely donated account lets people or training see prompts, or we cannot tell.
DEFAULT_ENABLED: tuple[str, ...] = tuple(provider.id for provider in ALL if provider.data.ok)


def detect(key: str) -> list[Provider]:
    """Every provider whose keys look like this one. Nothing is sent anywhere."""
    return [provider for provider in BY_ID.values() if provider.key_pattern.fullmatch(key)]


# Anything that looks like the start of a key, for the log filter in app.py.
SECRET = re.compile(r"(gsk_|sk-or-v1-|sk-ant-|sk-|csk-|tgp_v1_|AIza|AQ\.|remove_)[\w-]{6,}")
