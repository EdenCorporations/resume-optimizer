"""Rotation, cooldown, failover, quarantine and limits."""

from __future__ import annotations

import json

import pytest

from src import catalog, models
from src.donations import Donations
from src.keypool import KeyPool
from src.llm import (
    LLMBusy, LLMClient, LLMTooLong, LLMUnavailable, SessionKey, SessionKeyRejected, strict_schema,
)
from src.providers import BY_ID, Model, parse_duration
from src.stages import GapOutput, LetterOutput, ScoreOutput, SuggestionOutput
from tests.conftest import OWNER, groq_key

BIG, SMALL, EXTRA = models.GROQ_TEXT_DEFAULT


def add(store, vault, *letters):
    donations = Donations(store, vault, lambda provider, key: [Model("openai/gpt-oss-120b", "text")])
    return [donations.donate(groq_key(letter), True)["removal_token"] for letter in letters]


def ask(llm, **options):
    return llm.structured(LetterOutput, "system", "user", max_tokens=100, **options)


def test_rotation_is_even_across_donated_and_owner_keys(llm, network, store, vault):
    add(store, vault, "a", "b", "c")
    for _ in range(8):
        ask(llm)
    used = [key for key, _ in network.calls]
    assert {key: used.count(key) for key in set(used)} == {groq_key("a"): 2, groq_key("b"): 2, groq_key("c"): 2, OWNER: 2}
    assert used[:4] == used[4:]


def test_rotation_counter_is_shared_between_instances(settings, store, vault, http, network, clock):
    add(store, vault, "a")
    first, second = (
        LLMClient(settings, KeyPool(store, vault, OWNER, clock, use_donated=True), http, clock=clock, sleep=clock.advance) for _ in range(2)
    )
    ask(first)
    ask(second)
    assert len({key for key, _ in network.calls}) == 2


def test_rate_limited_key_fails_over_to_the_next_key_on_the_same_model(llm, network, store, vault):
    add(store, vault, "a")
    network.fail(429, key=groq_key("a"), headers={"retry-after": "30"})
    network.fail(429, key=OWNER, model=SMALL)
    for _ in range(3):
        ask(llm)
    assert [call for call in network.calls if call[0] == groq_key("a")] == [(groq_key("a"), BIG)]
    assert (OWNER, BIG) in network.calls


def test_cooldown_respects_retry_after_and_is_per_model(pool, llm, network, clock):
    network.fail(429, model=BIG, headers={"retry-after": "30"}, times=1)
    ask(llm)
    assert network.calls == [(OWNER, BIG), (OWNER, SMALL)]
    ask(llm)
    assert network.calls[-1] == (OWNER, SMALL)
    clock.advance(31)
    ask(llm)
    assert network.calls[-1] == (OWNER, BIG)


@pytest.mark.parametrize("value,seconds", [
    ("7", 7), ("7.66s", 7.66), ("2m59.5s", 179.5), ("1h2m3s", 3723), ("250ms", 0.25), ("5m", 300), ("", None), ("soon", None),
])
def test_retry_durations(value, seconds):
    assert parse_duration(value) == (pytest.approx(seconds) if seconds is not None else None)


def test_retry_hint_in_the_message_is_used_without_a_header(pool, llm, network, clock):
    network.fail(429, message="Rate limit reached. Please try again in 1m30s.")
    with pytest.raises(LLMBusy) as caught:
        ask(llm)
    assert 85 <= caught.value.retry_after <= 90


def test_short_cooldown_is_waited_out(llm, network):
    network.fail(429, headers={"retry-after": "4"}, times=3)
    assert ask(llm).body
    assert len(network.calls) == 4


def test_attempts_are_bounded(settings, llm, network, store, vault):
    add(store, vault, *"abcdefghij")
    network.fail(500)
    with pytest.raises((LLMUnavailable, LLMBusy)):
        ask(llm)
    assert len(network.calls) == settings.max_attempts


def test_server_errors_are_not_reported_as_rate_limits(llm, network):
    network.fail(500)
    with pytest.raises(LLMUnavailable):
        ask(llm)


def test_time_is_bounded(settings, pool, http, network, clock):
    def slow(key, model, payload):
        clock.advance(20)
        import httpx
        raise httpx.ReadTimeout("slow")

    network.rules.append(slow)
    llm = LLMClient(settings, pool, http, clock=clock, sleep=clock.advance)
    started = clock.now
    with pytest.raises(LLMUnavailable):
        ask(llm)
    assert clock.now - started <= settings.stage_budget_seconds + settings.attempt_timeout_seconds
    assert len(network.calls) <= 3


def test_reading_a_scan_fits_in_one_function_call(settings, pool, network, clock):
    """Both providers hang until their timeout, one after the other."""
    from dataclasses import replace

    import httpx

    def hang(request):
        if request.url.host == "redis.test":
            return network.handle(request)
        network.calls.append((request.headers["authorization"].removeprefix("Bearer "), "any"))
        clock.advance(request.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("slow")

    http = httpx.Client(transport=httpx.MockTransport(hang))
    llm = LLMClient(replace(settings, openrouter_api_key="or"), pool, http, clock=clock, sleep=clock.advance)
    started = clock.now
    with pytest.raises(LLMUnavailable):
        llm.read_images([b"image"])
    assert {key for key, _ in network.calls} == {"or", OWNER}
    assert clock.now - started <= 50


def test_rejected_key_is_quarantined_and_not_used_again(pool, llm, network, store, vault):
    add(store, vault, "a")
    network.fail(401, key=groq_key("a"))
    for _ in range(6):
        ask(llm)
    assert [key for key, _ in network.calls].count(groq_key("a")) == 1
    health = pool.health()
    assert (health["keys_active"], health["keys_paused"]) == (1, 1)


def test_rejected_owner_key_leaves_the_pool_running(llm, network, store, vault):
    add(store, vault, "a")
    network.fail(401, key=OWNER)
    for _ in range(4):
        ask(llm)
    assert [key for key, _ in network.calls].count(OWNER) == 1


def test_decommissioned_model_is_dropped_for_everyone(pool, llm, network, store, vault, clock):
    add(store, vault, "a")
    network.fail(400, model=BIG, code="model_decommissioned", message="has been decommissioned")
    for _ in range(4):
        ask(llm)
    assert [model for _, model in network.calls].count(BIG) == 1
    assert pool.health()["models_available"] == 2
    clock.advance(catalog.DROP_SECONDS + 5)
    assert pool.health()["models_available"] == 3


def test_missing_model_needs_the_owner_or_two_donors(store, vault, clock, network, http, settings):
    add(store, vault, "a", "b")
    pool = KeyPool(store, vault, "", clock, use_donated=True)
    llm = LLMClient(settings, pool, http, clock=clock, sleep=clock.advance)
    network.fail(404, key=groq_key("a"), model=BIG, code="model_not_found")
    for _ in range(4):
        ask(llm)
    assert pool.health()["models_available"] == 3, "one donor's blocked model must not affect others"
    network.fail(404, key=groq_key("b"), model=BIG, code="model_not_found")
    for _ in range(3):
        ask(llm)
    assert pool.health()["models_available"] == 2


def test_invalid_output_is_retried_on_another_model_without_cooldown(pool, llm, network):
    import httpx

    replies = iter(['{"body": 5}'])

    def broken(key, model, payload):
        content = next(replies, None)
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]}) if content else None

    network.rules.append(broken)
    assert ask(llm).body.startswith("Dear")
    assert network.calls == [(OWNER, BIG), (OWNER, SMALL)]
    assert pool.health()["keys_ready"] == 1


def test_oversized_request_is_reported_as_too_long(llm, network):
    network.fail(413, code="rate_limit_exceeded", message="Request too large")
    with pytest.raises(LLMTooLong):
        ask(llm)


def test_gateway_is_used_after_groq(settings, pool, http, network, clock):
    from dataclasses import replace

    llm = LLMClient(replace(settings, gateway_api_key="gw"), pool, http, clock=clock, sleep=clock.advance)
    network.fail(500, key=OWNER)
    assert ask(llm).body
    assert network.calls[-1] == ("gw", models.GATEWAY_TEXT_DEFAULT[0])
    assert "reasoning_effort" not in network.payloads[-1] and network.payloads[-1]["temperature"] == 0.3 and network.payloads[-1]["max_tokens"] == 100


def test_session_key_is_the_only_key_used_and_is_never_stored(llm, network, store, vault):
    add(store, vault, "a")
    mine = groq_key("m")
    own = SessionKey(BY_ID["groq"], mine)
    before = json.dumps(network.redis._data)
    ask(llm, session_key=own)
    network.fail(429, key=mine, headers={"retry-after": "60"})
    with pytest.raises(LLMBusy):
        ask(llm, session_key=own)
    assert {key for key, _ in network.calls} == {mine}
    assert json.dumps(network.redis._data) == before


def test_rejected_session_key_is_reported(llm, network):
    network.fail(401, key=groq_key("m"))
    with pytest.raises(SessionKeyRejected):
        ask(llm, session_key=SessionKey(BY_ID["groq"], groq_key("m")))
    assert len(network.calls) == 1


def test_owner_key_still_works_while_redis_is_down(llm, network):
    network.redis_down = True
    assert ask(llm).body


def test_health_is_aggregate_only(pool, store, vault):
    add(store, vault, "a", "b")
    health = pool.health()
    assert set(health) == {"status", "keys_active", "keys_ready", "keys_resting", "keys_paused", "models_available", "providers"}
    assert (health["status"], health["keys_active"], health["keys_ready"]) == ("ready", 3, 3)


def test_empty_pool(store, vault, clock, settings, http):
    pool = KeyPool(store, vault, "", clock, use_donated=True)
    assert pool.health()["status"] == "empty"
    with pytest.raises(LLMUnavailable, match="your own key"):
        ask(LLMClient(settings, pool, http, clock=clock, sleep=clock.advance))


@pytest.mark.parametrize("schema", [ScoreOutput, GapOutput, SuggestionOutput, LetterOutput])
def test_schemas_meet_strict_mode_rules(schema):
    def walk(node):
        if isinstance(node, dict):
            assert "$ref" not in node and "$defs" not in node
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(strict_schema(schema))


def test_model_configuration(monkeypatch):
    assert not set(models.GROQ_TEXT_DEFAULT) & models.GROQ_RETIRED
    monkeypatch.setenv("GROQ_MODELS", "llama-3.3-70b-versatile, custom/model")
    assert models.groq_text_models() == ["custom/model"]
    monkeypatch.setenv("GROQ_MODELS", "")
    monkeypatch.setenv("GROQ_MODEL", "meta-llama/llama-4-maverick-17b-128e-instruct")
    assert models.groq_text_models() == list(models.GROQ_TEXT_DEFAULT)


def test_custom_model_gets_json_object_mode(llm, network, monkeypatch):
    monkeypatch.setenv("GROQ_MODELS", "custom/model")
    ask(llm)
    assert network.payloads[-1]["response_format"] == {"type": "json_object"}
    assert "JSON" in network.payloads[-1]["messages"][0]["content"]
