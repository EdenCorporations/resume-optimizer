"""DONATIONS_ENABLED: off by default, and what off means."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app import create_app
from config import Settings
from tests.conftest import OWNER, groq_key

KEY = groq_key("d")


@pytest.fixture
def off(settings, store, http):
    return create_app(replace(settings, donations_enabled=False), store, http).test_client()


def donate(client):
    return client.post("/api/keys/donate", json={"key": KEY, "consent": True})


def test_the_switch_is_off_unless_asked_for(monkeypatch):
    assert Settings().donations_enabled is False
    monkeypatch.delenv("DONATIONS_ENABLED", raising=False)
    assert Settings.load().donations_enabled is False
    for value in ("", "0", "false", "no", "off", "maybe"):
        monkeypatch.setenv("DONATIONS_ENABLED", value)
        assert Settings.load().donations_enabled is False, value
    for value in ("1", "true", "YES", " on "):
        monkeypatch.setenv("DONATIONS_ENABLED", value)
        assert Settings.load().donations_enabled is True, value


def test_the_owner_chooses_the_companies(monkeypatch):
    assert Settings.load().key_providers == ("groq", "openrouter", "cerebras", "openai", "anthropic")
    for value, expected in ((" OpenAI, groq ", ("groq", "openai")), ("gemini", ("gemini",)), ("grok", ("groq",)), ("groq,nonsense", ("groq",))):
        monkeypatch.setenv("KEY_PROVIDERS", value)
        assert Settings.load().key_providers == expected, value
    monkeypatch.setenv("CRON_SECRET", " s3cret ")
    assert Settings.load().cron_secret == "s3cret"


def test_the_start_page_names_only_who_can_read_a_resume(settings, store, http):
    def line(**changes):
        page = create_app(replace(settings, **changes), store, http).test_client().get("/").get_data(as_text=True)
        return next(row for row in page.split("\n") if "Your resume goes to" in row)

    alone = line(donations_enabled=False)
    assert "Your resume goes to Groq, which runs" in alone and "OpenAI" not in alone and "lent" not in alone
    chosen = line(key_providers=("groq", "gemini"), gateway_api_key="gw", openrouter_api_key="or")
    assert "Groq, Google Gemini, OpenRouter and Vercel AI Gateway" in chosen


def test_off_refuses_donations_before_touching_groq_or_the_store(off, network):
    response = donate(off)
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "donations_disabled"
    assert "own key" in response.get_json()["error"]["message"]
    assert not network.key_checks and not network.redis._data.get("ro:keys")


def test_off_uses_only_the_owner_key_even_with_keys_in_the_store(client, off, network, body):
    assert donate(client).status_code == 201, "stored while the switch was on"
    for _ in range(4):
        assert off.post("/api/stage/score", json=body).status_code == 200
    assert {key for key, _ in network.calls} == {OWNER}
    network.calls.clear()
    network.fail(429, key=OWNER, headers={"retry-after": "40"})
    limited = off.post("/api/stage/score", json=body)
    assert limited.status_code == 503 and limited.get_json()["error"]["code"] == "busy"
    assert "your own key" in limited.get_json()["error"]["message"]
    assert KEY not in {key for key, _ in network.calls}, "a stored key must not take over when the owner's is limited"


def test_off_health_counts_only_the_owner_key(client, off):
    donate(client)
    assert client.get("/api/pool/health").get_json()["keys_active"] == 2
    health = off.get("/api/pool/health").get_json()
    assert health["keys_active"] == 1 and health["keys_paused"] == 0 and health["donations_open"] is False


def test_off_still_removes_a_stored_key(client, off, network):
    token = donate(client).get_json()["removal_token"]
    removed = off.post("/api/keys/remove", json={"token": token})
    assert removed.status_code == 200 and removed.get_json() == {"last4": KEY[-4:], "provider": "Groq"}
    assert not network.redis._data["ro:keys"] and not network.redis._data["ro:fingerprints"]


def test_off_pages_offer_your_own_key_and_no_donation_form(off):
    page = off.get("/keys").get_data(as_text=True)
    assert 'id="donate-form"' not in page and "Loan slip" not in page and "Your stub" not in page
    assert 'id="own-key"' in page and "this tab" in page and "console.groq.com/keys" in page
    assert 'id="remove-form"' in page, "earlier donors can still remove a key"
    start = off.get("/").get_data(as_text=True)
    assert "Lend a key" not in start and "someone has lent" not in start and "Use your own key" in start


def test_on_pages_show_the_loan_slip(client):
    page = client.get("/keys").get_data(as_text=True)
    assert 'id="donate-form"' in page and "Loan slip" in page and "Your stub" in page and 'id="remove-form"' in page
    assert 'id="own-key"' in page, "using your own key stays possible"
    start = client.get("/").get_data(as_text=True)
    assert "Lend a key" in start and "someone has lent" in start


def test_own_key_works_when_the_shared_limit_is_reached(off, network, body):
    network.fail(429, key=OWNER, headers={"retry-after": "40"})
    mine = groq_key("m")
    assert off.post("/api/stage/score", json=body).status_code == 503
    assert off.post("/api/stage/score", json=body, headers={"X-Groq-Key": mine}).status_code == 200
    network.fail(429, key=mine, headers={"retry-after": "40"})
    limited = off.post("/api/stage/score", json=body, headers={"X-Groq-Key": mine}).get_json()["error"]
    assert limited["code"] == "busy" and limited["message"].startswith("Your key")
