from __future__ import annotations

import io
import json
import os
from pathlib import Path

# Never let a developer's real environment or .env reach the tests.
for name in (
    "GROQ_API_KEY", "GROQ_MODELS", "GROQ_MODEL", "GROQ_VISION_MODELS", "GROQ_BASE_URL", "AI_GATEWAY_API_KEY",
    "AI_GATEWAY_MODELS", "VERCEL_OIDC_TOKEN", "OPENROUTER_API_KEY", "OPENROUTER_MODELS", "OPENROUTER_MODEL",
    "BRAVE_API_KEY", "FIRECRAWL_API_KEY", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN",
    "KV_REST_API_URL", "KV_REST_API_TOKEN", "KEY_ENCRYPTION_SECRET", "VERCEL", "APP_ENV", "DONATIONS_ENABLED",
):
    os.environ[name] = ""

import httpx
import pytest

from app import create_app
from config import Settings
from src.keypool import KeyPool
from src.llm import LLMClient
from src.storage import MemoryStore, StoreError, UpstashStore
from src.vault import Vault
from tests import mock_groq

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "public" / "static" / "samples"
SECRET = "test-secret-that-is-long-enough-0123456789"
REDIS = "https://redis.test"


def groq_key(letter: str) -> str:
    return "gsk_" + letter * 48 + "Zz9" + letter


OWNER = groq_key("o")


class Clock:
    def __init__(self, now: float = 1_800_000_000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Network:
    """Fake Groq, Upstash and gateway behind one httpx transport."""

    def __init__(self, clock: Clock):
        self.redis = MemoryStore(clock)
        self.redis_down = False
        self.calls: list[tuple[str, str]] = []      # (key, model) per completion
        self.payloads: list[dict] = []
        self.key_checks: list[str] = []
        self.rules: list = []                       # callables: (key, model, payload) -> Response | None
        self.key_status: dict[str, int] = {}

    def fail(self, status: int, key: str | None = None, model: str | None = None, code: str = "",
             message: str = "", headers: dict | None = None, times: int | None = None) -> None:
        left = [times]

        def rule(call_key, call_model, payload):
            if (key and key != call_key) or (model and model != call_model) or left[0] == 0:
                return None
            if left[0] is not None:
                left[0] -= 1
            return httpx.Response(status, json={"error": {"code": code, "message": message}}, headers=headers or {})

        self.rules.append(rule)

    def handle(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "redis.test":
            if self.redis_down:
                raise httpx.ConnectError("down")
            assert request.headers["authorization"] == "Bearer redis-token"
            assert path in ("/pipeline", "/multi-exec")
            try:
                rows = self.redis.pipeline(json.loads(request.content))
            except StoreError as exc:
                return httpx.Response(400, json={"error": str(exc)})
            return httpx.Response(200, json=[{"result": row} for row in rows])
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        if host == "api.groq.com" and path.endswith("/models"):
            self.key_checks.append(key)
            status = self.key_status.get(key, 200)
            return httpx.Response(status, json={"data": [{"id": m} for m in mock_groq.MODELS]})
        if path.endswith("/chat/completions"):
            payload = json.loads(request.content)
            self.calls.append((key, payload["model"]))
            self.payloads.append(payload)
            for rule in self.rules:
                response = rule(key, payload["model"], payload)
                if response is not None:
                    return response
            return httpx.Response(200, json=mock_groq.completion(payload))
        raise AssertionError(f"Unexpected request to {host}")


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def network(clock):
    return Network(clock)


@pytest.fixture
def http(network):
    return httpx.Client(transport=httpx.MockTransport(network.handle))


@pytest.fixture
def store(http):
    """The real REST client talking to a fake Upstash."""
    return UpstashStore(REDIS, "redis-token", http)


@pytest.fixture
def vault():
    return Vault(SECRET)


@pytest.fixture
def settings():
    return Settings(
        groq_api_key=OWNER, redis_url=REDIS, redis_token="redis-token",
        key_encryption_secret=SECRET, production=True, on_vercel=True, donations_enabled=True,
    )


@pytest.fixture
def pool(store, vault, clock):
    return KeyPool(store, vault, OWNER, clock, use_donated=True)


@pytest.fixture
def llm(settings, pool, http, clock):
    return LLMClient(settings, pool, http, clock=clock, sleep=clock.advance)


@pytest.fixture
def app(settings, store, http):
    application = create_app(settings, store, http)
    application.testing = False
    return application


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def docx_bytes():
    return (SAMPLES / "sample-resume.docx").read_bytes()


@pytest.fixture
def pdf_bytes():
    return (SAMPLES / "sample-resume.pdf").read_bytes()


@pytest.fixture
def job():
    return json.loads((SAMPLES / "sample.json").read_text(encoding="utf-8"))


@pytest.fixture
def resume_text(docx_bytes):
    from src.docx_editor import DocxEditor

    return DocxEditor(docx_bytes).extract_text()


@pytest.fixture
def body(job, resume_text):
    return {"resume_text": resume_text, "job_title": job["job_title"], "job_description": job["job_description"]}


def upload(client, url: str, data: bytes, name: str, **fields):
    return client.post(url, data={"resume": (io.BytesIO(data), name), **fields}, content_type="multipart/form-data")
