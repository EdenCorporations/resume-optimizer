"""Each provider's adapter against recorded-style replies: keys, lists, questions, answers and errors."""

from __future__ import annotations

import json
import re
from dataclasses import replace

import pytest

from src import donations, providers
from src.donations import DonationError, identify
from src.keypool import Candidate
from src.llm import named_schema
from src.providers import BY_ID, FREE, MAX_PRICE, Model, Refused, classify, detect
from src.stages import SuggestionOutput
from tests import fake_providers
from tests.conftest import OWNER, groq_key
from tests.fake_providers import KEYS

ALL = sorted(BY_ID)
BEST = {
    "groq": "openai/gpt-oss-120b", "openrouter": "openai/gpt-oss-120b", "gemini": "gemini-2.5-flash-lite", "cerebras": "gpt-oss-120b",
    "together": "zai-org/GLM-5.3-Flash", "openai": "gpt-6-luna", "anthropic": "claude-haiku-5-5",
}


def listed(llm, name):
    return {model.id: model for model in llm.list_models(BY_ID[name], KEYS[name])}


# -- whose key is this? ----------------------------------------------------


@pytest.mark.parametrize("name", ALL)
def test_a_key_is_recognised_by_its_format_alone(name, network):
    assert [provider.id for provider in detect(KEYS[name])] == [name]
    assert not network.requests, "recognising a key sends nothing"


@pytest.mark.parametrize("key", [
    "", "hello", "gsk_short", "sk-ant-admin01-" + "a" * 60, "sk-ant-oat01-" + "a" * 60, "sk-admin-" + "a" * 60, "tgo_v1_" + "a" * 40,
    "sk-or-v1-tooshort", KEYS["groq"] + "!", KEYS["openai"] + " x", "remove_" + "a" * 32, "https://api.groq.com/" + KEYS["groq"],
])
def test_other_text_and_admin_keys_are_not_recognised(key):
    assert detect(key) == []


@pytest.fixture
def lookalike(monkeypatch):
    """A second provider whose keys look like Cerebras's."""
    twin = type("Twin", (providers.Cerebras,), {"id": "twin", "name": "Twin AI", "base_url": "https://api.twin.test/v1"})()
    monkeypatch.setitem(BY_ID, "twin", twin)
    return twin


def test_an_ambiguous_key_is_never_tried_anywhere(client, network, lookalike):
    key = KEYS["cerebras"]
    response = client.post("/api/keys/donate", json={"key": key, "consent": True, "billing_ok": True})
    problem = response.get_json()["error"]
    assert response.status_code == 409 and problem["code"] == "choose_provider"
    assert problem["providers"] == [{"id": "cerebras", "name": "Cerebras"}, {"id": "twin", "name": "Twin AI"}]
    assert not network.requests, "the key went nowhere before the donor chose"

    chosen = client.post("/api/keys/donate", json={"key": key, "consent": True, "billing_ok": True, "provider": "cerebras"})
    assert chosen.status_code == 201 and chosen.get_json()["provider"] == "Cerebras"
    assert {request.url.host for request in network.requests} == {"api.cerebras.ai"}


def test_a_choice_cannot_send_a_key_to_the_wrong_company(client, network):
    response = client.post("/api/keys/donate", json={"key": KEYS["groq"], "consent": True, "provider": "openai"})
    assert response.status_code == 201 and response.get_json()["provider"] == "Groq"
    assert {request.url.host for request in network.requests} == {"api.groq.com"}


def test_no_address_from_a_visitor_is_ever_used(client, network):
    body = {"key": KEYS["groq"], "consent": True, "base_url": "https://evil.test", "url": "https://evil.test", "provider": "https://evil.test"}
    assert client.post("/api/keys/donate", json=body).status_code == 201
    assert {request.url.host for request in network.requests} == {"api.groq.com"}


def test_a_lent_key_ignores_the_owners_custom_address_in_production(settings, pool, http, clock, network):
    from src.llm import LLMClient

    llm = LLMClient(replace(settings, groq_base_url="https://proxy.test/v1"), pool, http, clock=clock)
    llm.list_models(BY_ID["groq"], groq_key("d"))
    assert network.requests[-1].url.host == "api.groq.com"
    assert llm._address(BY_ID["groq"], OWNER) == "https://proxy.test/v1", "the owner's own key still may"


@pytest.mark.parametrize("name", ["gemini", "together"])
def test_providers_that_may_read_prompts_are_off_and_say_why(client, network, name):
    assert name not in providers.DEFAULT_ENABLED
    problem = client.post("/api/keys/donate", json={"key": KEYS[name], "consent": True, "billing_ok": True}).get_json()["error"]
    assert problem["code"] == "provider_off" and BY_ID[name].name in problem["message"] and BY_ID[name].data.summary in problem["message"]
    assert not network.requests


def test_identify_names_the_provider_and_its_costs_without_sending_the_key(client, network):
    answer = client.post("/api/keys/identify", json={"key": KEYS["openai"]}).get_json()
    assert answer["name"] == "OpenAI" and answer["bills"] is True and "billed" in answer["cost"] and answer["suggested_cap"] == donations.BILLED_CAP
    assert client.post("/api/keys/identify", json={"key": KEYS["groq"]}).get_json()["bills"] is False
    unknown = client.post("/api/keys/identify", json={"key": "nonsense"}).get_json()["error"]
    assert unknown["code"] == "bad_format" and "Groq (gsk_)" in unknown["message"] and "Gemini" not in unknown["message"]
    assert not network.requests and KEYS["openai"] not in json.dumps(answer)


def test_every_provider_records_where_its_facts_come_from():
    for provider in providers.ALL:
        assert provider.base_url.startswith("https://") and provider.terms_note and provider.cost_note and provider.key_hint
        for link in (provider.keys_url, provider.terms_url, provider.docs_url, provider.data.source):
            assert link.startswith("https://"), provider.id
        assert re.fullmatch(r"\d{4}-\d\d-\d\d", provider.data.checked) and provider.data.summary and provider.data.review and provider.data.tier
    assert set(providers.DEFAULT_ENABLED) == {provider.id for provider in providers.ALL if provider.data.ok}


# -- reading the live list -------------------------------------------------


@pytest.mark.parametrize("name", ALL)
def test_the_live_list_is_read_with_that_providers_key_only(llm, network, name):
    models = listed(llm, name)
    assert models[BEST[name]].kind in ("text", "vision") and BY_ID[name].usable(models[BEST[name]])
    assert {key for _, key in network.lists} == {KEYS[name]} and {provider for provider, _ in network.lists} == {name}


def test_metadata_is_kept_where_the_provider_states_it(llm):
    router = listed(llm, "openrouter")
    assert router["openai/gpt-oss-20b"] == Model("openai/gpt-oss-20b", "text", 131072, 32768, "schema", (0.017, 0.085))
    assert router["z-ai/glm-5.3:free"].free and router["anthropic/claude-opus-5.6"].kind == "vision" and router["plain/no-json"].json is None
    claude = listed(llm, "anthropic")["claude-haiku-5-5"]
    assert (claude.kind, claude.context, claude.max_output, claude.json) == ("vision", 200000, 64000, "schema")
    assert listed(llm, "cerebras")["gpt-oss-120b"].price == (0.35, 0.75)
    assert listed(llm, "groq")["openai/gpt-oss-20b"].context == 131072


@pytest.mark.parametrize("name,expected", [
    ("groq", {"openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b", "qwen/qwen4-32b"}),
    ("openrouter", {"openai/gpt-oss-20b", "openai/gpt-oss-120b", "z-ai/glm-5.3:free"}),
    ("gemini", {"gemini-2.5-flash-lite", "gemini-3.1-flash-lite"}),
    ("cerebras", {"gpt-oss-120b", "inkling-2-small"}),                  # not the dear, the retired or the one this key lacks
    ("together", {"zai-org/GLM-5.3-Flash", "Prism-ML/Ternary-Bonsai-27B"}),
    ("openai", {"gpt-6-luna", "gpt-5.6-luna"}),                         # not a private fine-tune, nor a model of unknown price
    ("anthropic", {"claude-haiku-5-5"}),
])
def test_only_cheap_known_chat_models_are_usable(llm, name, expected):
    assert {model.id for model in listed(llm, name).values() if BY_ID[name].usable(model)} == expected


def test_nothing_dear_or_of_unknown_price_runs_on_a_key_that_bills():
    for provider in providers.ALL:
        if provider.bills:
            assert not provider.usable(Model("gpt-oss-120b", "text", json="schema"))
            assert not provider.usable(Model("gpt-oss-120b", "text", json="schema", price=(MAX_PRICE[0] + 0.01, 0.1)))
            assert not provider.usable(Model("gpt-oss-120b", "text", json="schema", price=(0.1, MAX_PRICE[1] + 0.01)))
        for price in provider.prices.values():
            assert price <= MAX_PRICE and price[1] <= MAX_PRICE[1]
    # The lend page says "about one US cent": a long question and the longest answer, at the highest price allowed.
    assert (9000 * MAX_PRICE[0] + 2600 * MAX_PRICE[1]) / 1_000_000 <= 0.011


@pytest.mark.parametrize("name,kind", [
    ("openai/gpt-oss-120b", "text"), ("gpt-6-luna", "text"), ("claude-haiku-5-5", "text"), ("qwen/qwen4-32b", "text"), ("qwen/qwen3-vl-32b", "vision"),
    ("whisper-large-v3-turbo", "audio"), ("gpt-4o-mini-tts", "audio"), ("gemini-2.5-flash-preview-tts", "audio"), ("text-embedding-3-large", "embedding"),
    ("BAAI/bge-large-en", "embedding"), ("meta-llama/llama-guard-4-12b", "moderation"), ("openai/gpt-oss-safeguard-20b", "moderation"),
    ("omni-moderation-latest", "moderation"), ("gpt-image-2", "image"), ("black-forest-labs/FLUX.2", "image"), ("somebody/mystery-1", "unknown"),
    ("compound", "unknown"), ("qwen3-coder-480b", "unknown"), ("openrouter/auto", "unknown"),
])
def test_names_are_a_cautious_second_choice(name, kind):
    assert classify(name) == kind


def test_metadata_wins_over_the_name():
    assert classify("somebody/mystery-1", ["text"], ["text"]) == "text"
    assert classify("somebody/mystery-1", ["text", "image"], ["text"]) == "vision"
    assert classify("gpt-6-luna", ["text"], ["text", "image"]) == "image"
    assert classify("nice-chat", ["audio"], ["text"]) == "audio"
    assert classify("llama-guard-9", ["text"], ["text"]) == "moderation", "a verdict is text too"


def test_a_rejected_key_an_outage_and_an_admin_key_are_told_apart(llm, network, http):
    network.key_status[KEYS["openai"]] = 401
    with pytest.raises(Refused, match="rejected"):
        listed(llm, "openai")
    network.fakes["anthropic"].down = True
    with pytest.raises(Refused, match="unreachable"):
        listed(llm, "anthropic")
    network.fakes["cerebras"].lists_down = True
    with pytest.raises(Refused, match="unreachable"):
        listed(llm, "cerebras")
    router = network.fakes["openrouter"]
    old = router.list
    router.list = lambda request: fake_providers.httpx.Response(200, json={"data": {"is_management_key": True}}) if request.url.path.endswith("/key") else old(request)
    with pytest.raises(Refused, match="wrong_kind"):
        listed(llm, "openrouter")


# -- asking and answering --------------------------------------------------


def question(name, model, images=False):
    content = [{"type": "text", "text": "Read this"}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}}] if images else "the question"
    messages = ([] if images else [{"role": "system", "content": "the rules"}]) + [{"role": "user", "content": content}]
    return BY_ID[name].request(model, messages, 900, 0.3, None if images else named_schema(SuggestionOutput))


def test_each_request_matches_the_documented_shape(llm):
    schema = named_schema(SuggestionOutput)[1]
    sent = {name: question(name, listed(llm, name)[BEST[name]]) for name in ALL}
    strict = {"type": "json_schema", "json_schema": {"name": "suggestionoutput", "strict": True, "schema": schema}}
    for name in ("groq", "openrouter", "cerebras", "together", "openai"):
        path, body = sent[name]
        assert path == "/chat/completions" and body["response_format"] == strict and body["model"] == BEST[name], name
    assert sent["groq"][1] | {"messages": 0, "response_format": 0} == {
        "model": "openai/gpt-oss-120b", "messages": 0, "max_completion_tokens": 900, "temperature": 0.3, "reasoning_effort": "low", "include_reasoning": False, "response_format": 0,
    }
    assert sent["openai"][1]["store"] is False and sent["openai"][1]["reasoning_effort"] == "none" and "temperature" not in sent["openai"][1]
    assert sent["cerebras"][1]["max_completion_tokens"] == 900 and "max_tokens" not in sent["cerebras"][1]
    assert "JSON schema" in sent["together"][1]["messages"][0]["content"] and sent["together"][1]["max_tokens"] == 900
    path, body = sent["anthropic"]
    assert path == "/messages" and body["system"] == "the rules" and body["max_tokens"] == 900 and not {"temperature", "top_p", "response_format"} & set(body)
    assert body["output_config"] == {"format": {"type": "json_schema", "schema": schema}} and body["thinking"] == {"type": "disabled"}
    path, body = sent["gemini"]
    assert path == "/models/gemini-2.5-flash-lite:generateContent" and body["systemInstruction"] == {"parts": [{"text": "the rules"}]}
    assert body["generationConfig"] == {"maxOutputTokens": 900, "responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}, "thinkingConfig": {"thinkingBudget": 0}}


def test_every_openrouter_request_refuses_companies_that_keep_or_train_on_prompts(llm):
    routing = question("openrouter", listed(llm, "openrouter")["openai/gpt-oss-20b"])[1]["provider"]
    assert routing["data_collection"] == "deny" and routing["zdr"] is True and routing["max_price"] == {"prompt": 0.5, "completion": 2.0}


def test_images_are_sent_the_way_each_provider_wants():
    claude = question("anthropic", Model("claude-haiku-5-5", "vision"), True)[1]["messages"][0]["content"][1]
    assert claude == {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}}
    google = question("gemini", Model("gemini-2.5-flash-lite", "vision"), True)[1]["contents"][0]["parts"][1]
    assert google == {"inlineData": {"mimeType": "image/jpeg", "data": "QUJD"}}


@pytest.mark.parametrize("name", ALL)
def test_answers_are_read_and_the_key_goes_only_to_its_provider(llm, network, name):
    provider = BY_ID[name]
    model = listed(llm, name)[BEST[name]]
    outcome, text = llm.ask(Candidate("x", KEYS[name], provider, model), *question(name, model), 10)
    assert outcome == "ok" and SuggestionOutput.model_validate_json(text).suggestions
    assert {fake_providers.HOSTS[request.url.host] for request in network.requests if fake_providers.key_in(request) == KEYS[name]} == {name}


def test_an_answer_that_was_cut_short_is_not_used():
    with pytest.raises(ValueError):
        BY_ID["anthropic"].read({"stop_reason": "max_tokens", "content": [{"type": "text", "text": "{}"}]})


@pytest.mark.parametrize("name,kind", [(name, kind) for name in ALL for kind in fake_providers.ERRORS[name]])
def test_errors_mean_the_same_whoever_sends_them(name, kind):
    problem = BY_ID[name].problem(fake_providers.error(name, kind))
    assert problem.kind == kind
    assert (problem.delay > 0) == (kind in ("limited", "overloaded"))


@pytest.mark.parametrize("name,seconds", [("groq", 8), ("openrouter", 20), ("gemini", 17), ("openai", 12), ("anthropic", 33), ("cerebras", 30)])
def test_the_wait_a_provider_asks_for_is_respected(name, seconds):
    assert BY_ID[name].problem(fake_providers.error(name, "limited")).delay == seconds


def test_an_error_inside_a_200_reply_counts_as_an_error(llm, network):
    network.rules.append(lambda *_: fake_providers.httpx.Response(200, json={"error": {"code": 429, "message": "slow down"}}))
    model = Model("openai/gpt-oss-20b", "text", json="schema", price=(0.1, 0.1))
    assert llm.ask(Candidate("x", KEYS["openrouter"], BY_ID["openrouter"], model), "/chat/completions", {"model": model.id, "messages": []}, 5)[0] == "limited"


def test_an_error_code_can_never_carry_a_key_into_the_log():
    assert providers.plain_code(KEYS["openai"]) == "" and providers.plain_code("model_not_found") == "model_not_found" and providers.plain_code(429) == "429"


def test_scores_follow_the_documented_rule():
    fast, slow = (providers.score(Model("openai/gpt-oss-120b", "text", 131072, json="schema"), ms) for ms in (1000, 19000))
    assert 95 < fast <= 100 and fast > slow
    assert providers.score(Model("openai/gpt-oss-20b", "text", 131072, json="schema"), 100) < slow, "a preferred family comes before speed"
    assert Model.unpack(json.loads(json.dumps(Model("a", "text", 1, 2, "schema", FREE, True, True).pack()))) == Model("a", "text", 1, 2, "schema", FREE, True, True)


def test_identify_never_guesses():
    with pytest.raises(DonationError) as caught:
        identify(KEYS["openai"], ["groq"])
    assert caught.value.code == "provider_off"


@pytest.mark.parametrize("key", ["sk-" + "0a1b2c3d" * 4, "sk-" + "Ab3" * 16, "sk-kimi-" + "a" * 60, "sk-admin-" + "a" * 60, "sk-None-" + "a" * 40])
def test_other_companies_sk_keys_are_never_taken_for_openai(key):
    assert providers.detect(key) == []


@pytest.mark.parametrize("key", ["sk-proj-" + "a" * 60, "sk-svcacct-" + "b" * 60, "sk-" + "a" * 20 + "T3BlbkFJ" + "b" * 20])
def test_openai_keys_are_recognised(key):
    assert [provider.id for provider in providers.detect(key)] == ["openai"]
