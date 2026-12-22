"""Donating, duplicates, removal, encryption and leakage."""

from __future__ import annotations

import json
import logging
from dataclasses import replace

import pytest

from app import RedactKeys, create_app
from config import Settings
from src.storage import MemoryStore, make_store, UpstashStore
from src.vault import Vault, VaultError
from tests.conftest import OWNER, REDIS, SECRET, groq_key

KEY = groq_key("d")


def donate(client, key=KEY, consent=True):
    return client.post("/api/keys/donate", json={"key": key, "consent": consent})


def test_donate_then_remove(client, network):
    response = donate(client)
    assert response.status_code == 201
    result = response.get_json()
    assert result == {"last4": KEY[-4:], "removal_token": result["removal_token"], "provider": "Groq", "cap": 0, "state": "ready", "renewed": False}
    assert network.key_checks == [KEY], "the key must be tested against Groq"
    assert client.get("/api/pool/health").get_json()["keys_active"] == 2

    removed = client.post("/api/keys/remove", json={"token": result["removal_token"]})
    assert removed.status_code == 200 and removed.get_json() == {"last4": KEY[-4:], "provider": "Groq"}
    assert client.get("/api/pool/health").get_json()["keys_active"] == 1
    assert not network.redis._data["ro:keys"] and not network.redis._data["ro:fingerprints"]
    again = client.post("/api/keys/remove", json={"token": result["removal_token"]})
    assert again.status_code == 404
    assert donate(client).status_code == 201, "a removed key can be donated again"


def test_consent_is_required(client, network):
    for value in (False, None, "true", 1):
        response = client.post("/api/keys/donate", json={"key": KEY, "consent": value})
        assert response.get_json()["error"]["code"] == "consent_required"
    assert not network.key_checks


@pytest.mark.parametrize("bad", ["", "sk-abc", "gsk_short", "gsk_" + "a" * 47 + "!", None, 5])
def test_bad_format_is_rejected_before_calling_groq(app, network, bad):
    response = app.test_client().post("/api/keys/donate", json={"key": bad, "consent": True})
    assert response.get_json()["error"]["code"] == "bad_format"
    assert not network.key_checks


@pytest.mark.parametrize("status,code", [(401, "key_rejected"), (403, "key_rejected"), (500, "key_unreachable")])
def test_key_groq_does_not_accept_is_not_saved(client, network, status, code):
    network.key_status[KEY] = status
    assert donate(client).get_json()["error"]["code"] == code
    assert "ro:keys" not in network.redis._data or not network.redis._data["ro:keys"]


def test_lending_the_same_key_again_replaces_a_lost_token(client, network):
    first = donate(client).get_json()
    again = donate(client)
    assert again.status_code == 201 and again.get_json()["renewed"] is True and first["renewed"] is False
    assert len(network.redis._data["ro:keys"]) == len(network.redis._data["ro:removals"]) == 1
    remove = lambda token: client.post("/api/keys/remove", json={"token": token}).status_code
    assert remove(first["removal_token"]) == 404, "the lost token stops working"
    assert remove(again.get_json()["removal_token"]) == 200
    assert not network.redis._data["ro:keys"] and not network.redis._data["ro:removals"]


def test_a_new_token_leaves_other_donors_alone(client):
    other = donate(client, KEY[:-1] + ("a" if KEY[-1] != "a" else "b")).get_json()["removal_token"]
    donate(client), donate(client)
    assert client.post("/api/keys/remove", json={"token": other}).status_code == 200


def test_the_owners_key_cannot_be_lent(client):
    assert donate(client, OWNER).get_json()["error"]["code"] == "duplicate"


def test_quarantined_key_can_be_reactivated(client, network):
    donate(client)
    key_id = next(iter(network.redis._data["ro:keys"]))
    network.redis.execute("HSET", "ro:quarantine", key_id, 1)
    assert client.get("/api/pool/health").get_json()["keys_paused"] == 1
    assert donate(client).get_json()["renewed"] is True
    assert client.get("/api/pool/health").get_json()["keys_paused"] == 0


def test_half_finished_donation_can_be_completed(client, network):
    network.redis.execute("HSET", "ro:fingerprints", Vault(SECRET).fingerprint(KEY), "orphan")
    assert donate(client).status_code == 201


def test_unknown_removal_tokens(client):
    for token in ("", "remove_" + "x" * 32, KEY, None):
        assert client.post("/api/keys/remove", json={"token": token}).status_code == 404


def test_nothing_sensitive_is_stored_in_the_clear(client, network):
    token = donate(client).get_json()["removal_token"]
    dump = json.dumps(network.redis._data)
    assert KEY not in dump and KEY[4:20] not in dump and token not in dump
    record = json.loads(next(iter(network.redis._data["ro:keys"].values())))
    assert record["ct"].startswith("v1.") and set(record) == {"ct", "fp", "last4", "at"}


def test_encryption_round_trip_and_tampering():
    vault = Vault(SECRET)
    sealed = vault.encrypt(KEY, "id-1")
    assert vault.decrypt(sealed, "id-1") == KEY
    assert vault.encrypt(KEY, "id-1") != sealed, "each encryption needs a fresh nonce"
    flipped = sealed[:-3] + ("A" if sealed[-3] != "A" else "B") + sealed[-2:]
    for token, context, reader in (
        (sealed, "id-2", vault), (flipped, "id-1", vault), (sealed, "id-1", Vault(SECRET + "x")), ("junk", "id-1", vault),
    ):
        with pytest.raises(VaultError):
            reader.decrypt(token, context)
    assert vault.fingerprint(KEY) == Vault(SECRET).fingerprint(KEY) != Vault(SECRET + "x").fingerprint(KEY)


def test_undecryptable_keys_are_skipped(client, network, body):
    donate(client)
    key_id = next(iter(network.redis._data["ro:keys"]))
    network.redis.execute("HSET", "ro:keys", key_id, json.dumps({"ct": "v1.broken", "fp": "x", "last4": "xxxx"}))
    for _ in range(3):
        assert client.post("/api/stage/score", json=body).status_code == 200
    assert {key for key, _ in network.calls} == {OWNER}


def test_keys_never_leak_into_responses_or_logs(client, network, body, caplog):
    caplog.set_level(logging.DEBUG)
    session = groq_key("s")
    seen = [donate(client), donate(client)]
    network.fail(401, key=KEY, message=f"Invalid API Key {KEY}")
    network.fail(401, key=session, message=f"Invalid API Key {session}")
    for _ in range(3):
        seen.append(client.post("/api/stage/score", json=body))
    seen.append(client.post("/api/stage/score", json=body, headers={"X-Groq-Key": session}))
    seen += [client.get("/api/pool/health"), client.get("/keys"), client.get("/")]
    text = "".join(r.get_data(as_text=True) + str(r.headers) for r in seen) + caplog.text
    for secret in (KEY, OWNER, session):
        assert secret not in text and secret[:16] not in text
    assert SECRET not in text and "redis-token" not in text


def test_log_filter_redacts_as_a_last_resort():
    record = logging.LogRecord("x", logging.INFO, "f", 1, "failed for %s", (KEY,), None)
    RedactKeys().filter(record)
    assert record.getMessage() == "failed for gsk_[redacted]"


@pytest.mark.parametrize("missing", [
    {"redis_url": "", "redis_token": ""}, {"key_encryption_secret": ""}, {"key_encryption_secret": "short"},
])
def test_production_without_storage_or_secret_disables_donations(settings, http, network, missing):
    changed = replace(settings, **missing)
    store = make_store(changed.redis_url, changed.redis_token) if missing.get("redis_url") == "" else UpstashStore(REDIS, "redis-token", http)
    client = create_app(changed, store, http).test_client()
    response = donate(client)
    assert response.status_code == 503 and response.get_json()["error"]["code"] == "donations_disabled"
    assert not network.key_checks
    assert client.get("/api/pool/health").get_json()["donations_open"] is False
    page = client.get("/keys").get_data(as_text=True)
    assert "switched off" in page and 'id="donate-form"' not in page


def test_local_development_uses_memory(http):
    app = create_app(Settings(groq_api_key=OWNER, donations_enabled=True), http=http)
    assert donate(app.test_client()).status_code == 201


def test_both_redis_variable_names_work(monkeypatch):
    monkeypatch.setenv("KV_REST_API_URL", "https://kv.test/")
    monkeypatch.setenv("KV_REST_API_TOKEN", "kv")
    loaded = Settings.load()
    assert (loaded.redis_url, loaded.redis_token) == ("https://kv.test", "kv")
    monkeypatch.setenv("UPSTASH_REDIS_REST_URL", "https://up.test")
    monkeypatch.setenv("UPSTASH_REDIS_REST_TOKEN", "up")
    assert Settings.load().redis_url == "https://up.test"
    assert isinstance(make_store("", ""), MemoryStore)


def test_storage_failure_while_donating_is_reported(client, network):
    network.redis_down = True
    response = donate(client)
    assert response.status_code == 503 and response.get_json()["error"]["code"] == "store_unavailable"


def test_donation_and_removal_are_rate_limited(client):
    codes = [donate(client, "bad").status_code for _ in range(9)]
    assert codes == [400] * 8 + [429]
    removals = [client.post("/api/keys/remove", json={"token": "x"}) for _ in range(11)]
    assert removals[-1].status_code == 429 and int(removals[-1].headers["Retry-After"]) > 0


def test_rate_limits_are_per_visitor_and_store_no_address(client, network):
    for _ in range(9):
        last = client.post("/api/keys/donate", json={}, headers={"x-vercel-forwarded-for": "203.0.113.9"})
    assert last.status_code == 429
    other = client.post("/api/keys/donate", json={}, headers={"x-vercel-forwarded-for": "203.0.113.10"})
    assert other.status_code == 400
    assert "203.0.113" not in json.dumps(network.redis._data)
