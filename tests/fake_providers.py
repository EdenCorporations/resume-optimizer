"""Recorded-style replies from every provider, in the shapes their documentation shows.

``Fake`` answers model lists, key checks and questions for one provider, and can be told to
lose a model, reject a key, run out of credit or go down.
"""

from __future__ import annotations

import copy
import json

import httpx

from tests import mock_groq

HEX = "0123456789abcdef" * 4

KEYS = {
    "groq": "gsk_" + "G" * 48 + "Zz9g",
    "openrouter": "sk-or-v1-" + HEX,
    "gemini": "AIza" + "S" * 31 + "Zz9g",
    "cerebras": "csk-" + "c" * 44 + "Zz9c",
    "together": "tgp_v1_" + "t" * 40 + "Zz9t",
    "openai": "sk-proj-" + "p" * 60 + "Zz9p",
    "anthropic": "sk-ant-api03-" + "a" * 80 + "Zz9a",
}
HOSTS = {
    "api.groq.com": "groq", "openrouter.ai": "openrouter", "generativelanguage.googleapis.com": "gemini", "api.cerebras.ai": "cerebras",
    "api.together.ai": "together", "api.openai.com": "openai", "api.anthropic.com": "anthropic",
}


def router_row(name, price=("0.0000001", "0.0000004"), inputs=("text",), outputs=("text",), can=("structured_outputs", "response_format", "max_tokens"), context=131072, expires=None):
    return {
        "id": name, "context_length": context, "architecture": {"input_modalities": list(inputs), "output_modalities": list(outputs)},
        "pricing": {"prompt": price[0], "completion": price[1], "request": "0"}, "top_provider": {"context_length": context, "max_completion_tokens": 32768, "is_moderated": False},
        "supported_parameters": list(can), "expiration_date": expires,
    }


def claude_row(name, lifecycle="active", retires=None):
    yes = {"supported": True}
    return {
        "type": "model", "id": name, "display_name": name, "created_at": "2026-06-01T00:00:00Z", "lifecycle": lifecycle, "deprecated_at": None, "retires_at": retires,
        "max_input_tokens": 200000, "max_tokens": 64000,
        "capabilities": {"structured_outputs": yes, "image_input": yes, "pdf_input": yes, "effort": yes, "thinking": {"supported": True, "types": {"disabled": yes, "adaptive": yes}}},
    }


def cerebras_row(name, price=("0.00000035", "0.00000075"), **changes):
    return {
        "id": name, "pricing": {"prompt": price[0], "completion": price[1]},
        "capabilities": {"structured_outputs": True, "json_mode": True, "response_format": True, "reasoning": True, "vision": False},
        "supported_parameters": {"max_completion_tokens": True, "temperature": True}, "architecture": {"modality": "text"},
        "limits": {"max_context_length": 131072, "max_completion_tokens": 40960}, "deprecated": False, "preview": False, **changes,
    }


LISTS = {
    "groq": [
        {"id": "openai/gpt-oss-120b", "object": "model", "created": 1, "owned_by": "OpenAI", "active": True, "context_window": 131072, "max_completion_tokens": 65536},
        {"id": "openai/gpt-oss-20b", "object": "model", "created": 1, "owned_by": "OpenAI", "active": True, "context_window": 131072, "max_completion_tokens": 65536},
        {"id": "qwen/qwen3.8-27b", "object": "model", "created": 1, "owned_by": "Alibaba", "active": True, "context_window": 131072, "max_completion_tokens": 16384},
        {"id": "qwen/qwen4-32b", "object": "model", "created": 1, "owned_by": "Alibaba", "active": True, "context_window": 131072, "max_completion_tokens": 32768},
        {"id": "whisper-large-v3", "object": "model", "created": 1, "owned_by": "OpenAI", "active": True, "context_window": 448},
        {"id": "openai/gpt-oss-safeguard-20b", "object": "model", "created": 1, "owned_by": "OpenAI", "active": True, "context_window": 131072},
        {"id": "canopylabs/orpheus-v1-english", "object": "model", "created": 1, "owned_by": "Canopy", "active": True, "context_window": 4096},
        {"id": "somebody/mystery-1", "object": "model", "created": 1, "owned_by": "Somebody", "active": True, "context_window": 131072},
    ],
    "openrouter": [
        router_row("openai/gpt-oss-20b", ("0.000000017", "0.000000085")),
        router_row("openai/gpt-oss-120b", ("0.00000004", "0.0000002")),
        router_row("z-ai/glm-5.3:free", ("0", "0")),
        router_row("anthropic/claude-opus-5.6", ("0.000005", "0.000025"), ("text", "image")),
        router_row("openrouter/auto", ("-1", "-1")),
        router_row("google/gemini-image", ("0.0000001", "0.0000004"), ("text",), ("text", "image")),
        router_row("qwen/qwen3-embedding-8b", outputs=("embeddings",)),
        router_row("openai/whisper-x", inputs=("audio",)),
        router_row("meta-llama/llama-guard-4", inputs=("text", "image")),
        router_row("tiny/short-context", context=8192),
        router_row("plain/no-json", can=("max_tokens",)),
        router_row("old/leaving", expires="2020-01-01"),
        {"id": "broken/row"},
    ],
    "gemini": [
        {"name": "models/gemini-2.5-flash-lite", "displayName": "Flash-Lite", "inputTokenLimit": 1048576, "outputTokenLimit": 65536, "supportedGenerationMethods": ["generateContent", "countTokens"], "thinking": True},
        {"name": "models/gemini-3.1-flash-lite", "displayName": "Flash-Lite", "inputTokenLimit": 1048576, "outputTokenLimit": 65536, "supportedGenerationMethods": ["generateContent"], "thinking": True},
        {"name": "models/gemini-3-flash-image", "displayName": "Image", "inputTokenLimit": 65536, "outputTokenLimit": 32768, "supportedGenerationMethods": ["generateContent"]},
        {"name": "models/gemini-embedding-001", "displayName": "Embedding", "inputTokenLimit": 2048, "outputTokenLimit": 1, "supportedGenerationMethods": ["embedContent"]},
    ],
    "cerebras": [
        cerebras_row("gpt-oss-120b"), cerebras_row("inkling-2-small", ("0.00000019", "0.0000015"), preview=True),
        cerebras_row("qwen-3.8-27b", ("0.00000099", "0.00000149")), cerebras_row("llama-3.1-8b", deprecated=True), cerebras_row("not-on-this-key"),
    ],
    "together": [
        {"id": "zai-org/GLM-5.3-Flash", "object": "model", "created": 0, "type": "chat", "display_name": "GLM", "context_length": 202752, "pricing": {"input": 0.15, "output": 0.5}},
        {"id": "Prism-ML/Ternary-Bonsai-27B", "object": "model", "created": 0, "type": "chat", "display_name": "Bonsai", "context_length": 65536, "pricing": {"input": 0, "output": 0}},
        {"id": "deepseek-ai/DeepSeek-V4.1", "object": "model", "created": 0, "type": "chat", "display_name": "DeepSeek", "context_length": 131072, "pricing": {"input": 0.6, "output": 1.7}},
        {"id": "black-forest-labs/FLUX.2", "object": "model", "created": 0, "type": "image", "display_name": "FLUX"},
        {"id": "meta-llama/Llama-Guard-4-12B", "object": "model", "created": 0, "type": "moderation", "display_name": "Guard", "context_length": 131072},
    ],
    "openai": [
        {"id": "gpt-6-luna", "object": "model", "created": 1, "owned_by": "system", "shutdown_date": None},
        {"id": "gpt-5.6-luna", "object": "model", "created": 1, "owned_by": "system", "shutdown_date": None},
        {"id": "gpt-6-sol", "object": "model", "created": 1, "owned_by": "system", "shutdown_date": None},
        {"id": "ft:gpt-6-luna:private-company::abc", "object": "model", "created": 1, "owned_by": "user-abc", "shutdown_date": None},
        {"id": "text-embedding-3-large", "object": "model", "created": 1, "owned_by": "system"},
        {"id": "omni-moderation-latest", "object": "model", "created": 1, "owned_by": "system"},
        {"id": "gpt-4o-mini-tts", "object": "model", "created": 1, "owned_by": "system"},
        {"id": "gpt-image-2", "object": "model", "created": 1, "owned_by": "system"},
    ],
    "anthropic": [claude_row("claude-haiku-5-5"), claude_row("claude-opus-5-6"), claude_row("claude-haiku-4-5-20251001"), claude_row("claude-haiku-3-5", "retired")],
}

# (status, body, headers) as each provider documents or is known to send them.
ERRORS = {
    "groq": {
        "bad_key": (401, {"error": {"message": "Invalid API Key", "type": "invalid_request_error", "code": "invalid_api_key"}}, {}),
        "no_credit": (400, {"error": {"message": "API access blocked", "type": "invalid_request_error", "code": "blocked_api_access"}}, {}),
        "limited": (429, {"error": {"message": "Rate limit reached. Please try again in 7.66s.", "type": "tokens", "code": "rate_limit_exceeded"}}, {"retry-after": "8"}),
        "model_gone": (400, {"error": {"message": "The model has been decommissioned", "type": "invalid_request_error", "code": "model_decommissioned"}}, {}),
        "model_missing": (404, {"error": {"message": "The model does not exist or you do not have access to it.", "code": "model_not_found"}}, {}),
        "too_long": (413, {"error": {"message": "Request too large", "code": "rate_limit_exceeded"}}, {}),
    },
    "openrouter": {
        "bad_key": (401, {"error": {"code": 401, "message": "User not found."}}, {}),
        "no_credit": (402, {"error": {"code": 402, "message": "Insufficient credits"}}, {}),
        "limited": (429, {"error": {"code": 429, "message": "Rate limited", "metadata": {"error_type": "rate_limit_exceeded"}}}, {"retry-after": "20"}),
        "model_missing": (404, {"error": {"code": 404, "message": "No endpoints found matching your data policy"}}, {}),
        "too_long": (400, {"error": {"code": 400, "message": "This endpoint's maximum context length is 8192 tokens"}}, {}),
        "overloaded": (503, {"error": {"code": 503, "message": "No available provider"}}, {}),
    },
    "gemini": {
        "bad_key": (400, {"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT", "details": [{"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "API_KEY_INVALID"}]}}, {}),
        "no_credit": (402, {"error": {"code": 402, "message": "Prepay credit is empty", "status": "RESOURCE_EXHAUSTED"}}, {}),
        "limited": (429, {"error": {"code": 429, "message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED", "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "17s"}]}}, {}),
        "model_missing": (404, {"error": {"code": 404, "message": "models/x is not found", "status": "NOT_FOUND"}}, {}),
        "overloaded": (503, {"error": {"code": 503, "message": "The model is overloaded.", "status": "UNAVAILABLE"}}, {}),
    },
    "cerebras": {
        "bad_key": (401, {"message": "Wrong API Key", "type": "invalid_request_error", "param": "api_key", "code": "wrong_api_key"}, {}),
        "no_credit": (402, {"message": "Payment required", "type": "payment_required", "code": "payment_required"}, {}),
        "limited": (429, {"message": "Tokens per minute limit exceeded", "type": "too_many_tokens_error", "code": "token_quota_exceeded"}, {}),
        "model_missing": (404, {"message": "Model x does not exist or you do not have access to it.", "type": "not_found_error", "code": "model_not_found"}, {}),
    },
    "together": {
        "bad_key": (401, {"error": {"message": "Invalid API key provided", "type": "invalid_request_error", "param": None, "code": "invalid_api_key"}}, {}),
        "no_credit": (402, {"error": {"message": "Credit limit exceeded", "type": "credit_limit", "param": None, "code": None}}, {}),
        "limited": (429, {"error": {"message": "Rate limited", "type": "rate_limit", "param": None, "code": None}}, {}),
        "model_missing": (404, {"error": {"message": "Unable to access model x", "type": "invalid_request_error", "code": "model_not_available"}}, {}),
        "too_long": (413, {"error": {"message": "Request too large", "type": "invalid_request_error"}}, {}),
    },
    "openai": {
        "bad_key": (401, {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error", "param": None, "code": "invalid_api_key"}}, {}),
        "no_credit": (429, {"error": {"message": "You exceeded your current quota", "type": "insufficient_quota", "param": None, "code": "credit_balance_exhausted"}}, {}),
        "limited": (429, {"error": {"message": "Rate limit reached", "type": "requests", "param": None, "code": "rate_limit_exceeded"}}, {"retry-after": "12"}),
        "model_missing": (404, {"error": {"message": "The model does not exist or you do not have access to it.", "type": "invalid_request_error", "code": "model_not_found"}}, {}),
        "overloaded": (503, {"error": {"message": "Overloaded", "type": "server_error", "code": "server_is_overloaded"}}, {}),
    },
    "anthropic": {
        "bad_key": (401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}, "request_id": "req_1"}, {}),
        "no_credit": (400, {"type": "error", "error": {"type": "invalid_request_error", "message": "Your credit balance is too low to access the Anthropic API."}, "request_id": "req_1"}, {}),
        "limited": (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "This request would exceed your rate limit"}, "request_id": "req_1"}, {"retry-after": "33"}),
        "model_missing": (404, {"type": "error", "error": {"type": "not_found_error", "message": "model: claude-x"}, "request_id": "req_1"}, {}),
        "too_long": (413, {"type": "error", "error": {"type": "request_too_large", "message": "Request exceeds the maximum size"}, "request_id": "req_1"}, {}),
        "overloaded": (529, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}, "request_id": "req_1"}, {}),
    },
}


def error(provider: str, kind: str) -> httpx.Response:
    status, body, headers = ERRORS[provider][kind]
    return httpx.Response(status, json=body, headers=headers)


def key_in(request: httpx.Request) -> str:
    return request.headers.get("x-goog-api-key") or request.headers.get("authorization", "").removeprefix("Bearer ")


class Fake:
    """One provider's API."""

    def __init__(self, provider: str):
        self.provider = provider
        self.rows = copy.deepcopy(LISTS[provider])
        self.down = False           # no connection at all
        self.lists_down = False     # questions work, the model list does not
        self.bad_answers: set[str] = set()      # models whose answers are not usable

    def lose(self, model: str) -> None:
        self.rows = [row for row in self.rows if row.get("id", row.get("name", "")).removeprefix("models/") != model]

    def names(self) -> list[str]:
        return [row.get("id", row.get("name", "")).removeprefix("models/") for row in self.rows]

    def list(self, request: httpx.Request) -> httpx.Response:
        if self.lists_down:
            return httpx.Response(503, text="upstream error")
        path = request.url.path
        if self.provider == "openrouter" and path.endswith("/key"):
            return httpx.Response(200, json={"data": {"label": "x", "limit": None, "limit_remaining": None, "usage": 0, "is_free_tier": True, "is_management_key": False}})
        if self.provider == "cerebras":
            if path.startswith("/public/"):
                assert not key_in(request), "the public list must not see the key"
                return httpx.Response(200, json={"object": "list", "data": self.rows})
            return httpx.Response(200, json={"object": "list", "data": [{"id": row["id"], "object": "model", "created": 0, "owned_by": "Cerebras"} for row in self.rows if row["id"] != "not-on-this-key"]})
        if self.provider == "together":
            return httpx.Response(200, json=self.rows)
        if self.provider == "gemini":
            return httpx.Response(200, json={"models": self.rows})
        return httpx.Response(200, json={"object": "list", "data": self.rows, "has_more": False})

    def answer(self, model: str, payload: dict) -> httpx.Response:
        if model not in self.names():
            return error(self.provider, "model_missing")
        text = "Sure! Here are some thoughts." if model in self.bad_answers else mock_groq.answer(as_openai(self.provider, payload))
        if self.provider == "gemini":
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}], "role": "model"}, "finishReason": "STOP"}], "modelVersion": model})
        if self.provider == "anthropic":
            return httpx.Response(200, json={"id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": [{"type": "text", "text": text}], "stop_reason": "end_turn"})
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "model": model, "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}]})


def model_in(provider: str, request: httpx.Request, payload: dict) -> str:
    return request.url.path.rsplit("/", 1)[1].split(":")[0] if provider == "gemini" else payload["model"]


def as_openai(provider: str, payload: dict) -> dict:
    """The same question in the shape ``mock_groq`` understands."""
    if provider == "gemini":
        shape = (payload["generationConfig"].get("responseFormat") or {}).get("text", {}).get("schema")
        messages = [{"role": "system", "content": payload.get("systemInstruction", {"parts": [{"text": ""}]})["parts"][0]["text"]},
                    *({"role": "user", "content": row["parts"][0]["text"]} for row in payload["contents"])]
    elif provider == "anthropic":
        shape = ((payload.get("output_config") or {}).get("format") or {}).get("schema")
        messages = [{"role": "system", "content": payload.get("system", "")}, *payload["messages"]]
    else:
        return payload
    if not shape:
        return {"messages": messages}
    return {"messages": [{**messages[0], "content": messages[0]["content"] + json.dumps(shape)}, *messages[1:]], "response_format": {"type": "json_object"}}
