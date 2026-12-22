"""Encryption and fingerprints for donated keys.

Separate subkeys are derived from KEY_ENCRYPTION_SECRET for each purpose, so a
fingerprint can never help anyone attack the ciphertext.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_PREFIX = "v1."


class VaultError(RuntimeError):
    """A stored key could not be decrypted."""


class Vault:
    def __init__(self, secret: str):
        if not secret:
            raise ValueError("A secret is required")
        self._cipher = AESGCM(self._derive(secret, b"resume-optimizer/aes-256-gcm"))
        self._mac_key = self._derive(secret, b"resume-optimizer/hmac")

    @staticmethod
    def _derive(secret: str, purpose: bytes) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose).derive(secret.encode())

    def encrypt(self, plaintext: str, context: str) -> str:
        """Encrypt with AES-256-GCM. ``context`` ties the result to one record."""
        nonce = os.urandom(12)
        sealed = self._cipher.encrypt(nonce, plaintext.encode(), context.encode())
        return _PREFIX + base64.urlsafe_b64encode(nonce + sealed).decode()

    def decrypt(self, token: str, context: str) -> str:
        try:
            if not token.startswith(_PREFIX):
                raise ValueError
            raw = base64.urlsafe_b64decode(token[len(_PREFIX):])
            return self._cipher.decrypt(raw[:12], raw[12:], context.encode()).decode()
        except (ValueError, InvalidTag):
            raise VaultError("Stored key could not be decrypted") from None

    def _mac(self, purpose: str, value: str) -> str:
        return hmac.new(self._mac_key, f"{purpose}:{value}".encode(), hashlib.sha256).hexdigest()

    def fingerprint(self, api_key: str) -> str:
        return self._mac("fingerprint", api_key)

    def token_hash(self, token: str) -> str:
        return self._mac("removal", token)

    def client_id(self, address: str) -> str:
        """Pseudonym for an IP address, so rate limiting never stores the address."""
        return self._mac("client", address)[:24]


def new_removal_token() -> str:
    return "remove_" + secrets.token_urlsafe(24)
