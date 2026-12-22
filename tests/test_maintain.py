"""The pool looking after itself: finding, testing, dropping and replacing models, money, limits and old records."""

from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from app import RedactKeys, create_app
from src import catalog, donations, keypool, maintain, models
from src.donations import Donations
from src.keypool import Candidate, KeyPool
from src.llm import LLMBusy, LLMClient, LLMNoKey, LLMUnavailable, SessionKey, SessionKeyRejected
from src.providers import BY_ID, Model
from src.stages import LetterOutput
from src.storage import MemoryStore
from tests.conftest import OWNER, SECRET, groq_key
from tests.fake_providers import KEYS, router_row

LENT = ("cerebras", "openai", "anthropic", "openrouter")


@pytest.fixture
def lend(store, vault, llm, maintainer):
    """Lend a key the way the site does, and return what the donor is told."""
    desk = Donations(store, vault, llm.list_models, OWNER, welcome=maintainer.welcome)

    def lend(name, key=None, cap=None):
        return desk.donate(key or KEYS[name], True, cap=cap, billing_ok=True)

    lend.desk = desk
    return lend


@pytest.fixture
def alone(settings, store, vault, http, clock):
    """A pool with lent keys only."""
    pool = KeyPool(store, vault, "", clock, use_donated=True)
    llm = LLMClient(replace(settings, groq_api_key=""), pool, http, clock=clock, sleep=clock.advance)
    keeper = maintain.Maintainer(store, pool, llm, clock)
    llm.rescue = keeper.rescue
    return llm


def ask(llm, **options):
    return llm.structured(LetterOutput, "system", "user", max_tokens=100, **options)


def key_id(network, name):
    return next(key for key in network.redis._data["ro:keys"] if keypool.provider_of(key) == name)


# -- a new key works by itself ---------------------------------------------


@pytest.mark.parametrize("name", LENT)
def test_a_lent_key_is_listed_tested_and_used(network, lend, alone, name):
    result = lend(name)
    assert result["state"] == "ready" and result["provider"] == BY_ID[name].name
    assert len(network.calls) == 1, "one short test, no more"
    assert "Robin Vale" in json.dumps(network.payloads[0]), "the test uses an invented person"
    assert ask(alone).body.startswith("Dear")
    assert network.calls[-1][0] == KEYS[name]


def test_a_second_key_from_the_same_provider_costs_no_test(network, lend):
    lend("openai")
    lend("openai", KEYS["openai"][:-1] + "q")
    assert len(network.calls) == 1


def test_a_model_that_fails_the_test_never_joins(network, lend, alone, clock, maintainer):
    network.fakes["openai"].bad_answers = {"gpt-6-luna"}
    assert lend("openai")["state"] == "waiting"
    maintainer.refresh()
    assert network.asked("openai") == ["gpt-6-luna", "gpt-5.6-luna"], "a failure is remembered, and the next best is tried"
    ask(alone)
    assert network.calls[-1] == (KEYS["openai"], "gpt-5.6-luna")
    clock.advance(catalog.FAIL_SECONDS + 1)
    maintainer.refresh()
    assert network.asked("openai").count("gpt-6-luna") == 2, "a week later it gets another chance"


@pytest.mark.parametrize("answer,ok", [
    ('{"suggestions": []}', False), ("not json", False), ('{"suggestions": "x"}', False),
    (lambda rows: rows[:1], False),
    (lambda rows: [rows[0], {**rows[1], "replacement_text": "Led moving 1,200 book records to a new system."}], False),
    (lambda rows: [rows[0], {**rows[1], "replacement_text": "Helped with moving 1,200 book records to Kubernetes."}], False),
    (lambda rows: [rows[0], {**rows[1], "original_text": "Managed a shop."}], False),
    (lambda rows: rows, True),
])
def test_the_fixed_test_checks_json_and_instructions(answer, ok):
    from tests.mock_groq import TEST_ANSWER

    text = answer if isinstance(answer, str) else json.dumps({"suggestions": answer(TEST_ANSWER["suggestions"])})
    assert maintain.follows_instructions(text) is ok


def test_a_slow_model_fails(network, lend, clock, store):
    def slow(key, model, payload):
        clock.advance(maintain.TOO_SLOW + 1)

    network.rules.append(slow)
    assert lend("openai")["state"] == "waiting"
    assert json.loads(store.execute("HGET", catalog.QUALIFIED, "openai/gpt-6-luna"))["ok"] is False


def test_a_refused_schema_is_tried_once_more_in_json_mode(network, lend, alone, store, maintainer):
    """Groq's own models are gone, so a new one has to be tested, and it does not take our schema."""
    for name in models.GROQ_TEXT_DEFAULT:
        network.fakes["groq"].lose(name)
    import httpx
    network.rules.append(lambda key, model, payload: httpx.Response(400, json={"error": {"message": "json_schema is not supported"}}) if payload["response_format"]["type"] == "json_schema" else None)
    lend.desk._list_models = lambda provider, key: [replace(model, json="schema") for model in maintainer._llm.list_models(provider, key)]
    assert lend("groq", groq_key("d"))["state"] == "ready"
    assert ask(alone).body and network.payloads[-1]["response_format"] == {"type": "json_object"}


# -- models come and go ----------------------------------------------------


def test_a_model_that_disappears_is_dropped_and_found_again(network, lend, alone, maintainer, clock):
    lend("openai")
    maintainer.refresh()
    used = lambda: (ask(alone), network.calls[-1][1])[1]
    assert used() == "gpt-6-luna"
    row = next(row for row in network.fakes["openai"].rows if row["id"] == "gpt-6-luna")
    network.fakes["openai"].lose("gpt-6-luna")
    maintainer.refresh()
    assert used() == "gpt-5.6-luna", "gone from the list, so nobody asks for it"
    tests = network.asked("openai").count("gpt-6-luna")
    network.fakes["openai"].rows.append(row)
    maintainer.refresh()
    assert used() == "gpt-6-luna" and network.asked("openai").count("gpt-6-luna") == tests + 1, "its earlier test still counts"


def test_a_model_the_provider_calls_gone_is_dropped_at_once(network, lend, alone, maintainer, clock, store):
    lend("openai")
    maintainer.refresh()
    import httpx
    network.rules.append(lambda key, model, payload: httpx.Response(410, json={"error": {"message": "This model has been retired"}}) if model == "gpt-6-luna" else None)
    ask(alone)
    ask(alone)
    assert network.asked("openai")[-3:] == ["gpt-6-luna", "gpt-5.6-luna", "gpt-5.6-luna"], "asked once, then left alone"
    network.rules.clear()
    clock.advance(catalog.DROP_SECONDS + 1)
    before = len(network.calls)
    maintainer.refresh()
    ask(alone)
    assert "Robin Vale" in json.dumps(network.payloads[before]) and network.calls[-1][1] == "gpt-6-luna", "tested again before it is used again"


def test_when_every_chosen_groq_model_is_gone_the_owners_key_finds_another(llm, network, maintainer):
    for name in models.GROQ_TEXT_DEFAULT:
        network.fakes["groq"].lose(name)
    network.refuse("groq", "model_gone", model=models.GROQ_TEXT_DEFAULT[0])
    network.refuse("groq", "model_gone", model=models.GROQ_TEXT_DEFAULT[1])
    network.refuse("groq", "model_gone", model=models.GROQ_TEXT_DEFAULT[2])
    assert ask(llm).body, "one request drops all three, tests the best one left and uses it"
    assert [model for _, model in network.calls][-2:] == ["qwen/qwen4-32b"] * 2
    ask(llm)
    assert network.calls[-1] == (OWNER, "qwen/qwen4-32b") and len(network.calls) == 6


def test_a_rescue_is_not_repeated_for_every_visitor(alone, network, lend):
    network.fakes["openai"].bad_answers = {"gpt-6-luna", "gpt-5.6-luna"}
    lend("openai")
    for _ in range(4):
        with pytest.raises(LLMNoKey):
            ask(alone)
    assert len(network.calls) == 2 and len(network.lists) == 2


def test_the_last_good_list_is_kept_when_a_provider_does_not_answer(network, lend, alone, maintainer, store):
    lend("anthropic")
    before = store.execute("HGET", catalog.CATALOG, "anthropic")
    network.fakes["anthropic"].lists_down = True
    maintainer.refresh()
    assert store.execute("HGET", catalog.CATALOG, "anthropic") == before and ask(alone).body
    assert 0 < store.execute("TTL", maintain.FRESH) <= maintain.RETRY_SECONDS, "and it is asked again within the hour"
    network.fakes["anthropic"].lists_down, network.fakes["anthropic"].rows = False, []
    maintainer.refresh()
    assert store.execute("HGET", catalog.CATALOG, "anthropic") == before, "an empty list is a failure too"


def test_a_passing_block_on_the_list_never_costs_the_owner_their_key(network, llm, maintainer, store):
    network.key_status[OWNER] = 403
    maintainer.refresh()
    assert not store.execute("HKEYS", keypool.QUARANTINE) and ask(llm).body and network.calls[-1][0] == OWNER
    network.key_status[OWNER] = 401
    maintainer.refresh()
    assert len(store.execute("HKEYS", keypool.QUARANTINE)) == 1, "a key that is really rejected is paused"


def test_one_donors_blocked_models_do_not_shrink_the_list(network, lend, store):
    lend("openai")
    network.fakes["openai"].lose("gpt-6-luna")
    lend("openai", KEYS["openai"][:-1] + "q")
    assert {row["id"] for row in json.loads(store.execute("HGET", catalog.CATALOG, "openai"))["models"]} == {"gpt-6-luna", "gpt-5.6-luna"}


def test_a_better_model_is_tested_when_it_appears(network, lend, maintainer, alone):
    router = network.fakes["openrouter"]
    router.lose("openai/gpt-oss-120b")
    lend("openrouter")
    maintainer.refresh()
    asked = len(network.calls)
    maintainer.refresh()
    assert len(network.calls) == asked, "enough tested models, nothing better on the list: no quota is spent"
    router.rows.append(router_row("openai/gpt-oss-120b", ("0", "0")))
    maintainer.refresh()
    assert network.calls[-1][1] == "openai/gpt-oss-120b" and len(network.calls) == asked + 1
    ask(alone)
    assert network.calls[-1][1] == "openai/gpt-oss-120b", "free and in the best family"


# -- when the lists are refreshed ------------------------------------------


def test_only_one_instance_refreshes(maintainer, store, network):
    store.execute("SET", maintain.LOCK, "someone else", "EX", 58)
    assert maintainer.refresh() is False and not network.requests
    assert store.execute("GET", maintain.LOCK) == "someone else"
    store.execute("DEL", maintain.LOCK)
    assert maintainer.refresh() is True and store.execute("GET", maintain.LOCK) is None


def test_a_page_visit_refreshes_only_old_lists(client, network, clock):
    assert client.post("/api/pool/refresh").get_json() == {"refreshed": True}
    seen = len(network.lists)
    assert client.post("/api/pool/refresh").get_json() == {"refreshed": False} and len(network.lists) == seen
    clock.advance(maintain.FRESH_SECONDS + 1)
    assert client.post("/api/pool/refresh").get_json() == {"refreshed": True}
    assert not network.calls, "with the owner's models alive, a refresh spends no quota"


def test_the_cron_route_needs_its_secret(settings, store, http, network):
    for secret, header in (("", ""), ("", "Bearer "), ("cron-secret", ""), ("cron-secret", "Bearer wrong"), ("cron-secret", "cron-secret")):
        client = create_app(replace(settings, cron_secret=secret), store, http).test_client()
        assert client.get("/api/cron/refresh", headers={"Authorization": header}).status_code == 401
    assert not network.requests
    ran = client.get("/api/cron/refresh", headers={"Authorization": "Bearer cron-secret"})
    assert ran.status_code == 200 and ran.get_json() == {"refreshed": True} and network.lists


def test_a_refresh_fits_in_one_function_call(settings, store, vault, network, clock, lend):
    import httpx

    for name in LENT:
        lend(name)
        lend(name, KEYS[name][:-1] + ("8" if name == "openrouter" else "q"))

    def hang(request):
        if request.url.host == "redis.test":
            return network.handle(request)
        clock.advance(request.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("slow")

    pool = KeyPool(store, vault, OWNER, clock, use_donated=True)
    llm = LLMClient(settings, pool, httpx.Client(transport=httpx.MockTransport(hang)), clock=clock)
    started = clock.now
    assert maintain.Maintainer(store, pool, llm, clock).refresh()
    assert clock.now - started <= 50 < maintain.LOCK_SECONDS


# -- money -----------------------------------------------------------------


def test_keys_that_cost_nothing_go_first(network, lend, alone):
    lend("openai")
    lend("groq", groq_key("a"))
    lend("groq", groq_key("b"))
    network.calls.clear()
    for _ in range(4):
        ask(alone)
    assert {key for key, _ in network.calls} == {groq_key("a"), groq_key("b")}
    network.refuse("groq", "limited")
    ask(alone)
    assert network.calls[-1][0] == KEYS["openai"], "a key that bills steps in only when the others rest"


def test_no_credit_is_a_rest_and_not_a_rejection(network, lend, alone, clock, store):
    for name in ("openai", "anthropic"):
        lend(name)
    network.calls.clear()
    network.refuse("openai", "no_credit")
    for _ in range(4):
        ask(alone)
    assert [key for key, _ in network.calls].count(KEYS["openai"]) == 1
    assert not store.execute("HKEYS", keypool.QUARANTINE)
    network.rules.clear()
    network.calls.clear()
    clock.advance(keypool.NO_CREDIT_SECONDS + 1)
    for _ in range(2):
        ask(alone)
    assert KEYS["openai"] in {key for key, _ in network.calls}, "tried again after it may have been topped up"


def test_a_key_without_credit_can_be_lent_and_says_so(network, lend):
    network.refuse("anthropic", "no_credit")
    result = lend("anthropic")
    assert result["state"] == "no_credit" and result["removal_token"]


def test_a_rejected_key_is_quarantined(network, lend, alone, store):
    lend("openai")
    lend("anthropic")
    network.refuse("openai", "bad_key")
    for _ in range(4):
        ask(alone)
    assert store.execute("HKEYS", keypool.QUARANTINE) == [key_id(network, "openai")]


def test_a_donor_who_pays_is_told_first_and_gets_a_limit(client, network):
    told = client.post("/api/keys/donate", json={"key": KEYS["openai"], "consent": True})
    problem = told.get_json()["error"]
    assert told.status_code == 409 and problem["code"] == "billing_notice" and "billed to you" in problem["message"]
    assert not network.requests and not network.redis._data.get("ro:keys")
    lent = client.post("/api/keys/donate", json={"key": KEYS["openai"], "consent": True, "billing_ok": True}).get_json()
    assert lent["cap"] == donations.BILLED_CAP
    assert json.loads(next(iter(network.redis._data["ro:keys"].values())))["cap"] == donations.BILLED_CAP


@pytest.mark.parametrize("cap", [0, -1, 5001, 2.5, "10", True, [1]])
def test_a_daily_limit_must_be_a_sensible_number(client, network, cap):
    response = client.post("/api/keys/donate", json={"key": KEYS["openai"], "consent": True, "billing_ok": True, "daily_limit": cap})
    assert response.status_code == 400 and response.get_json()["error"]["code"] == "bad_cap" and not network.requests


def test_the_daily_limit_holds_and_starts_again_the_next_day(network, lend, alone, clock):
    lend("openai", cap=3)       # the test when it was lent is the first of the three
    ask(alone)
    ask(alone)
    with pytest.raises(LLMBusy):
        ask(alone)
    assert len(network.calls) == 3
    clock.advance(86400)
    ask(alone)
    assert len(network.calls) == 4


def test_the_daily_limit_holds_when_many_ask_at_once(vault):
    store = MemoryStore()
    gate = threading.Barrier(24)

    def try_once(number):
        pool = KeyPool(store, vault, use_donated=True)      # each one a server instance of its own
        gate.wait()
        return pool.reserve(Candidate("openai-1", "x", BY_ID["openai"], Model("m"), 10))

    with ThreadPoolExecutor(24) as workers:
        assert sum(workers.map(try_once, range(24))) == 10


def test_a_key_with_a_limit_is_not_used_when_it_cannot_be_counted(pool, network):
    network.redis_down = True
    assert pool.reserve(Candidate("openai-1", "x", BY_ID["openai"], Model("m"), 10)) is False
    assert pool.reserve(Candidate("openai-1", "x", BY_ID["openai"], Model("m"), 0)) is True


# -- turns and outages -----------------------------------------------------


def test_turns_are_fair_across_providers(network, lend, alone):
    for name in ("openai", "anthropic", "cerebras"):
        lend(name)
    network.calls.clear()
    for _ in range(9):
        ask(alone)
    used = [key for key, _ in network.calls]
    assert {name: used.count(KEYS[name]) for name in ("openai", "anthropic", "cerebras")} == {"openai": 3, "anthropic": 3, "cerebras": 3}


def test_an_outage_at_one_provider_costs_one_attempt(network, lend, alone):
    for number in "abcd":
        lend("groq", groq_key(number))
    lend("anthropic")
    network.calls.clear()
    network.fakes["groq"].down = True
    assert ask(alone).body
    tried = [request.url.host for request in network.requests if request.method == "POST"][-2:]
    assert tried == ["api.groq.com", "api.anthropic.com"], "its other keys are down too, so someone else is next"


def test_a_question_too_long_for_one_provider_can_fit_another(network, lend, alone):
    lend("groq", groq_key("a"))
    lend("anthropic")
    network.refuse("groq", "too_long")
    assert ask(alone).body and network.calls[-1][0] == KEYS["anthropic"]


def test_a_provider_switched_off_later_is_not_used_but_can_be_returned(network, lend, store, vault, clock, settings, http):
    token = lend("openai")["removal_token"]
    pool = KeyPool(store, vault, "", clock, use_donated=True, enabled=["groq"])
    assert pool.health()["keys_active"] == 0
    with pytest.raises(LLMUnavailable):
        ask(LLMClient(replace(settings, groq_api_key=""), pool, http, clock=clock, sleep=clock.advance))
    assert lend.desk.remove(token) == {"last4": KEYS["openai"][-4:], "provider": "OpenAI"}


# -- your own key ----------------------------------------------------------


@pytest.mark.parametrize("name", ["groq", *LENT])
def test_your_own_key_works_with_every_provider_and_leaves_no_trace(client, network, body, name):
    before = {key: value for key, value in network.redis._data.items() if not key.startswith("ro:rate")}
    for _ in range(2):
        answer = client.post("/api/stage/score", json=body, headers={"X-Own-Key": KEYS[name]})
        assert answer.status_code == 200, answer.get_json()
    assert {key for key, _ in network.calls} == {KEYS[name]} and len(network.calls) == 2
    assert {key: value for key, value in network.redis._data.items() if not key.startswith("ro:rate")} == before
    assert len({provider for provider, _ in network.lists}) <= 1 and len(network.lists) <= 2, "the public list is remembered"


def test_your_own_key_problems_are_named(llm, network):
    mine = SessionKey(BY_ID["openai"], KEYS["openai"])
    assert KEYS["openai"] not in repr(mine)
    network.refuse("openai", "no_credit")
    with pytest.raises(LLMUnavailable, match="OpenAI says your account has no credit"):
        ask(llm, session_key=mine)
    network.key_status[KEYS["anthropic"]] = 401
    with pytest.raises(SessionKeyRejected, match="Anthropic rejected your key"):
        ask(llm, session_key=SessionKey(BY_ID["anthropic"], KEYS["anthropic"]))


def test_an_unknown_or_switched_off_own_key_is_refused(client, network, body):
    for key in ("nonsense", KEYS["gemini"]):
        answer = client.post("/api/stage/score", json=body, headers={"X-Own-Key": key})
        assert answer.status_code == 400 and answer.get_json()["error"]["code"] == "session_key_rejected"
    assert not network.requests


# -- old records, privacy --------------------------------------------------


def test_keys_lent_before_there_were_other_providers_still_work(client, network, vault, body, store):
    """A record exactly as the last version wrote it: a bare id and four fields."""
    key, old_id, token = groq_key("d"), "0123456789abcdef", "remove_" + "k" * 32
    store.pipeline([
        ["HSET", "ro:keys", old_id, json.dumps({"ct": vault.encrypt(key, old_id), "fp": vault.fingerprint(key), "last4": key[-4:], "at": 1_790_000_000})],
        ["HSET", "ro:fingerprints", vault.fingerprint(key), old_id], ["HSET", "ro:removals", vault.token_hash(token), old_id],
    ])
    for _ in range(4):
        assert client.post("/api/stage/score", json=body).status_code == 200
    assert {used for used, _ in network.calls} == {key, OWNER} and {model for _, model in network.calls} == {models.GROQ_TEXT_DEFAULT[0]}
    renewed = client.post("/api/keys/donate", json={"key": key, "consent": True}).get_json()
    assert renewed["renewed"] is True and client.post("/api/keys/remove", json={"token": token}).status_code == 404
    token = renewed["removal_token"]
    assert client.get("/api/pool/health").get_json()["providers"] == ["Groq"]
    assert client.post("/api/keys/remove", json={"token": token}).get_json() == {"last4": key[-4:], "provider": "Groq"}
    assert not network.redis._data["ro:keys"] and not network.redis._data["ro:fingerprints"] and not network.redis._data["ro:removals"]


def test_with_nothing_else_the_owners_key_works_as_before(settings, store, http, network, body):
    client = create_app(replace(settings, donations_enabled=False), store, http).test_client()
    for _ in range(3):
        assert client.post("/api/stage/score", json=body).status_code == 200
    assert network.calls == [(OWNER, models.GROQ_TEXT_DEFAULT[0])] * 3 and not network.lists


def test_no_key_of_any_provider_leaks(client, network, body, caplog, store):
    caplog.set_level(logging.DEBUG)
    seen, tokens = [], []
    for name in ("groq", *LENT):
        sent = {"key": KEYS[name], "consent": True, "billing_ok": True}
        donor = {"x-vercel-forwarded-for": f"203.0.113.{len(tokens)}"}
        seen += [client.post(path, json=sent, headers=donor) for path in ("/api/keys/identify", "/api/keys/donate", "/api/keys/donate")]
        tokens.append(seen[-2].get_json()["removal_token"])
        network.refuse(name, "bad_key", key=KEYS[name])
    for _ in range(6):
        seen.append(client.post("/api/stage/score", json=body))
    for name in LENT:
        seen.append(client.post("/api/stage/score", json=body, headers={"X-Own-Key": KEYS[name]}))
    seen += [client.post("/api/pool/refresh"), client.get("/api/pool/health"), client.get("/keys"), client.get("/")]
    logs = caplog.text
    text = "".join(answer.get_data(as_text=True) + str(answer.headers) for answer in seen) + logs
    for secret in (*KEYS.values(), OWNER, SECRET):
        assert secret not in text and secret[:18] not in text
    assert not any(token in logs for token in tokens)
    stored = json.dumps(network.redis._data)
    assert not any(secret in stored or secret[10:30] in stored for secret in KEYS.values()) and not any(token in stored for token in tokens)


def test_public_health_has_totals_and_providers_only(client, network, lend):
    for name in ("openai", "anthropic"):
        lend(name)
    health = client.get("/api/pool/health").get_json()
    assert set(health) == {"status", "keys_active", "keys_ready", "keys_resting", "keys_paused", "models_available", "providers", "donations_open"}
    assert health["providers"] == ["Groq", "OpenAI", "Anthropic"] and health["keys_active"] == 3
    ids = list(network.redis._data["ro:keys"])
    assert not any(part in json.dumps(health) for one in ids for part in (one, one.split("-")[1]))


@pytest.mark.parametrize("name", sorted(KEYS))
def test_the_log_filter_knows_every_kind_of_key(name):
    record = logging.LogRecord("x", logging.INFO, "f", 1, "failed for %s", (KEYS[name],), None)
    RedactKeys().filter(record)
    assert "[redacted]" in record.getMessage() and KEYS[name][12:24] not in record.getMessage()
