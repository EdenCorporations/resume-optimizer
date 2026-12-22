"""Accepting and removing donated Groq keys."""

from __future__ import annotations

import json
import logging
import re
import secrets
import time
from typing import Callable

from src import keypool
from src.storage import Store
from src.vault import Vault, new_removal_token

logger = logging.getLogger(__name__)

KEY_FORMAT = re.compile(r"gsk_[A-Za-z0-9]{40,80}")

_CHECK_MESSAGES = {
    "rejected": "Groq rejected this key. Check that you copied all of it and that it has not been revoked.",
    "no_models": "This key works, but it cannot use any of the models this app needs.",
    "unreachable": "Groq could not be reached to test the key, so nothing was saved. Try again shortly.",
}


class DonationError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


class Donations:
    def __init__(
        self,
        store: Store,
        vault: Vault,
        check_key: Callable[[str], tuple[bool, str]],
        owner_key: str = "",
        max_keys: int = 500,
        blocked_reason: str = "",
        enabled: bool = True,
    ):
        self._store = store
        self._vault = vault
        self._check_key = check_key
        self._owner_key = owner_key
        self._max_keys = max_keys
        self.blocked_reason = blocked_reason
        self._enabled = enabled

    def donate(self, api_key: str, consent: bool) -> dict:
        if not self._enabled:
            raise DonationError("donations_disabled", self.blocked_reason + " You can use your own key for this session.", 403)
        if self.blocked_reason:
            raise DonationError("donations_disabled", "Donations are switched off. " + self.blocked_reason, 503)
        if consent is not True:
            raise DonationError("consent_required", "Tick the consent box before donating a key.")
        if not KEY_FORMAT.fullmatch(api_key):
            raise DonationError("bad_format", "That does not look like a Groq key. They start with gsk_.")
        if int(self._store.execute("HLEN", keypool.KEYS)) >= self._max_keys:
            raise DonationError("pool_full", "The pool is full right now. Thank you for offering.", 409)

        accepted, reason = self._check_key(api_key)
        if not accepted:
            status = 502 if reason == "unreachable" else 400
            raise DonationError("key_" + reason, _CHECK_MESSAGES[reason], status)

        duplicate = DonationError("duplicate", "This key is already in the pool.", 409)
        if api_key == self._owner_key:
            raise duplicate

        fingerprint = self._vault.fingerprint(api_key)
        key_id = secrets.token_hex(8)
        if not int(self._store.execute("HSETNX", keypool.FINGERPRINTS, fingerprint, key_id)):
            existing = self._store.execute("HGET", keypool.FINGERPRINTS, fingerprint)
            record, paused = self._store.pipeline([
                ["HGET", keypool.KEYS, existing],
                ["HGET", keypool.QUARANTINE, existing],
            ])
            if record and paused:
                # Groq accepts it again, so lift the pause. The first token still works.
                self._store.execute("HDEL", keypool.QUARANTINE, existing)
                raise DonationError(
                    "reactivated",
                    "This key was already in the pool but paused. It is active again, "
                    "and your original removal token still works.", 409,
                )
            if record:
                raise duplicate
            key_id = existing or key_id  # an earlier donation failed halfway: finish it

        token = new_removal_token()
        token_hash = self._vault.token_hash(token)
        record = {
            "ct": self._vault.encrypt(api_key, key_id),
            "fp": fingerprint,
            "last4": api_key[-4:],
            "at": int(time.time()),
        }
        self._store.pipeline([
            ["HSET", keypool.KEYS, key_id, json.dumps(record)],
            ["HSET", keypool.FINGERPRINTS, fingerprint, key_id],
            ["HSET", keypool.REMOVALS, token_hash, key_id],
        ], atomic=True)
        logger.info("Accepted a donated key as %s", key_id)
        return {"last4": record["last4"], "removal_token": token}

    def remove(self, token: str) -> dict:
        unknown = DonationError("unknown_token", "No key matches that removal token. It may already be removed.", 404)
        if not re.fullmatch(r"remove_[A-Za-z0-9_-]{20,64}", token):
            raise unknown
        token_hash = self._vault.token_hash(token)
        key_id = self._store.execute("HGET", keypool.REMOVALS, token_hash)
        raw = self._store.execute("HGET", keypool.KEYS, key_id) if key_id else None
        if not raw:
            raise unknown
        record = json.loads(raw)
        self._store.pipeline([
            ["HDEL", keypool.KEYS, key_id],
            ["HDEL", keypool.FINGERPRINTS, record["fp"]],
            ["HDEL", keypool.REMOVALS, token_hash],
            ["HDEL", keypool.QUARANTINE, key_id],
        ], atomic=True)
        logger.info("Removed donated key %s", key_id)
        return {"last4": record["last4"]}
