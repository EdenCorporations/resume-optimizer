"""The model ids chosen by hand: the owner's Groq models, and two fallbacks the owner pays for.

Models of other providers are found and tested at runtime. See ``src/providers.py`` and
``src/maintain.py``.

Checked on 2026-12-22 against:
  https://console.groq.com/docs/models and /docs/deprecations
  https://ai-gateway.vercel.sh/v1/models
  https://openrouter.ai/api/v1/models

Each list can be replaced with a comma-separated environment variable. Ids that
a provider has already shut down are ignored even if an old deployment still
sets them, and ids that disappear later are dropped at runtime (see
``src/keypool.py``).
"""

from __future__ import annotations

import os

# Order is preference order. All three support strict JSON schema output.
GROQ_TEXT_DEFAULT = (
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",  # Preview on Groq: used last, for extra rate-limit headroom.
)
GROQ_VISION_DEFAULT = ("qwen/qwen3.8-27b",)
GATEWAY_TEXT_DEFAULT = ("openai/gpt-oss-120b", "google/gemini-2.5-flash-lite")
# NVIDIA's free endpoints are left out: its trial terms forbid personal data, and a resume is that.
OPENROUTER_VISION_DEFAULT = ("google/gemma-4-31b-it:free",)

# Ids past the shutdown date on Groq's deprecations page. The models page still
# lists the two Llama 3.x ids, but their shutdown date (2026-08-16) has passed.
GROQ_RETIRED = frozenset({
    "meta-llama/llama-4-maverick-17b-128e-instruct",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "qwen/qwen3-32b",
    "qwen/qwen3.6-27b",
    "moonshotai/kimi-k2-instruct",
    "moonshotai/kimi-k2-instruct-0905",
    "groq/compound",
    "groq/compound-mini",
    "gemma2-9b-it",
})
OPENROUTER_RETIRED = frozenset({"nvidia/nemotron-nano-12b-v2-vl:free"})

# Models that accept response_format=json_schema with strict=true. Anything else
# (for example a custom id from the environment) gets JSON object mode instead.
JSON_SCHEMA_MODELS = frozenset({
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
    "google/gemini-2.5-flash-lite",
})


def _from_env(names: tuple[str, ...], default: tuple[str, ...], retired: frozenset[str]) -> list[str]:
    for name in names:
        raw = os.getenv(name, "")
        ids = [part.strip() for part in raw.split(",") if part.strip()]
        ids = [model for model in dict.fromkeys(ids) if model not in retired]
        if ids:
            return ids
    return list(default)


def groq_text_models() -> list[str]:
    return _from_env(("GROQ_MODELS", "GROQ_MODEL"), GROQ_TEXT_DEFAULT, GROQ_RETIRED)


def groq_vision_models() -> list[str]:
    return _from_env(("GROQ_VISION_MODELS",), GROQ_VISION_DEFAULT, GROQ_RETIRED)


def gateway_text_models() -> list[str]:
    return _from_env(("AI_GATEWAY_MODELS",), GATEWAY_TEXT_DEFAULT, frozenset())


def openrouter_vision_models() -> list[str]:
    return _from_env(
        ("OPENROUTER_MODELS", "OPENROUTER_MODEL"), OPENROUTER_VISION_DEFAULT, OPENROUTER_RETIRED
    )


def reasoning_params(model: str) -> dict:
    """Keep reasoning short: these are extraction and rewriting tasks."""
    if model.startswith("openai/gpt-oss"):
        return {"reasoning_effort": "low", "include_reasoning": False}
    if model.startswith("qwen/qwen3"):
        return {"reasoning_effort": "none"}
    return {}
