"""Accepting and removing lent keys, from any provider that is switched on."""

from __future__ import annotations

import json
import logging
import re
import secrets
import time
from typing import Callable, Iterable

from src import keypool, providers
from src.keypool import Candidate
from src.providers import Model, Provider, Refused
from src.storage import Store
from src.vault import Vault, new_removal_token

logger = logging.getLogger(__name__)

MAX_CAP = 5000
BILLED_CAP = 50     # requests a day, used when a donor who pays per request names no number


class DonationError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, **details):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details


def identify(key: str, enabled: Iterable[str], choice: str = "") -> Provider:
    """The provider a key belongs to, from its format alone.

    When several fit, the person has to say which: trying the key with each would show it to
    companies it does not belong to.
    """
    fits = providers.detect(key)
    enabled = set(enabled)
    if not fits:
        names = ", ".join(f"{provider.name} ({provider.key_hint})" for provider in providers.BY_ID.values() if provider.id in enabled)
        raise DonationError("bad_format", f"We don\u2019t recognise this key. We know keys from {names}.")
    if len(fits) > 1:
        chosen = [provider for provider in fits if provider.id == choice]
        if not chosen:
            raise DonationError(
                "choose_provider", "This key could belong to more than one company. Choose which one gave it to you.", 409,
                providers=[{"id": provider.id, "name": provider.name} for provider in fits],
            )
        fits = chosen
    provider = fits[0]
    if provider.id not in enabled:
        raise DonationError("provider_off", f"This is a key from {provider.name}, which this site does not use. {provider.data.summary if not provider.data.ok else ''}".strip(), 403)
    return provider


def _cap(value, provider: Provider) -> int:
    if value in (None, ""):
        return BILLED_CAP if provider.bills else 0
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_CAP:
        raise DonationError("bad_cap", f"The daily limit must be a whole number from 1 to {MAX_CAP:,}.")
    return value


class Donations:
    def __init__(
        self,
        store: Store,
        vault: Vault,
        list_models: Callable[[Provider, str], list[Model]],
        owner_key: str = "",
        max_keys: int = 500,
        blocked_reason: str = "",
        enabled: bool = True,
        key_providers: Iterable[str] = providers.DEFAULT_ENABLED,
        welcome: Callable[[Candidate, list[Model]], str] = lambda key, found: "ready",
    ):
        self._store = store
        self._vault = vault
        self._list_models = list_models
        self._owner_key = owner_key
        self._max_keys = max_keys
        self.blocked_reason = blocked_reason
        self._enabled = enabled
        self._providers = tuple(key_providers)
        self._welcome = welcome

    def donate(self, api_key: str, consent: bool, choice: str = "", cap=None, billing_ok: bool = False) -> dict:
        if not self._enabled:
            raise DonationError("donations_disabled", self.blocked_reason + " You can use your own key for this session.", 403)
        if self.blocked_reason:
            raise DonationError("donations_disabled", "Lending is switched off. " + self.blocked_reason, 503)
        if consent is not True:
            raise DonationError("consent_required", "Tick the consent box before lending a key.")
        provider = identify(api_key, self._providers, choice)
        limit = _cap(cap, provider)
        if provider.bills and billing_ok is not True:
            raise DonationError("billing_notice", f"{provider.name} can charge you for this. {provider.cost_note} Check the daily limit, then press the button again.", 409)
        if int(self._store.execute("HLEN", keypool.KEYS)) >= self._max_keys:
            raise DonationError("pool_full", "The pool is full right now. Thank you for offering.", 409)

        try:
            found = self._list_models(provider, api_key)
        except Refused as problem:
            raise self._refusal(provider, problem.reason) from None
        if not any(provider.usable(model) for model in found):
            raise DonationError("key_no_models", f"This key works, but it cannot use any {provider.name} model that is cheap and able enough for this app.")

        duplicate = DonationError("duplicate", "This key is already in the pool.", 409)
        if api_key == self._owner_key:
            raise duplicate

        fingerprint = self._vault.fingerprint(api_key)
        key_id = f"{provider.id}-{secrets.token_hex(8)}"
        if not int(self._store.execute("HSETNX", keypool.FINGERPRINTS, fingerprint, key_id)):
            existing = self._store.execute("HGET", keypool.FINGERPRINTS, fingerprint)
            record, paused = self._store.pipeline([
                ["HGET", keypool.KEYS, existing],
                ["HGET", keypool.QUARANTINE, existing],
            ])
            if record and paused:
                # The provider accepts it again, so lift the pause. The first token still works.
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
        if limit:
            record["cap"] = limit
        self._store.pipeline([
            ["HSET", keypool.KEYS, key_id, json.dumps(record)],
            ["HSET", keypool.FINGERPRINTS, fingerprint, key_id],
            ["HSET", keypool.REMOVALS, token_hash, key_id],
        ], atomic=True)
        logger.info("Accepted a lent %s key as %s", provider.name, key_id)
        # The key is saved, so from here on the donor must get their token whatever happens.
        try:
            state = self._welcome(Candidate(key_id, api_key, provider, Model(""), limit), found)
        except Exception as exc:  # noqa: BLE001
            logger.error("Could not prepare a new key: %s", type(exc).__name__)
            state = "waiting"
        return {"last4": record["last4"], "removal_token": token, "provider": provider.name, "cap": limit, "state": state}

    @staticmethod
    def _refusal(provider: Provider, reason: str) -> DonationError:
        if reason == "wrong_kind":
            return DonationError("key_wrong_kind", f"This key manages an account. Lend an ordinary {provider.name} API key instead.")
        if reason in ("rejected", "denied"):
            return DonationError("key_rejected", f"{provider.name} rejected this key. Check that you copied all of it, that it has not been revoked, and that it may list models.")
        return DonationError("key_unreachable", f"{provider.name} could not be reached to test the key, so nothing was saved. Try again shortly.", 502)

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
        logger.info("Removed lent key %s", key_id)
        return {"last4": record["last4"], "provider": providers.BY_ID[keypool.provider_of(key_id)].name}
