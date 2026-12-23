# Author: Animesh Kumar Dubey
"""Two kinds of signatures.

What the monitoring sends to the platform carries an HMAC with a secret that both sides know. What the
platform sends here is signed with its private Ed25519 key. This service has only the public half, so
it can check a command and could never write one.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization as form
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

MOST_SECONDS_APART = 60


def source_headers(source: str, secret: str, path: str, body: bytes) -> dict[str, str]:
    at = str(int(time.time()))
    signature = hmac.new(secret.encode(), f"{at}.{path}.".encode() + body, hashlib.sha256).hexdigest()
    return {"X-Source": source, "X-Signed-At": at, "X-Signature": signature}


class CommandKey:
    def __init__(self, public_key: str) -> None:
        """``public_key`` is base64 of the DER form, as Java and OpenSSL write it."""
        key = form.load_der_public_key(base64.b64decode(public_key))
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("The command key has to be an Ed25519 key")
        self.key = key

    def signed(self, at: str | None, signature: str | None, method: str, path: str, body: bytes) -> bool:
        """The method, the path and the time are part of it, so a request fits no other use."""
        try:
            if abs(time.time() - int(at or "")) > MOST_SECONDS_APART:
                return False
            self.key.verify(base64.b64decode(signature or ""), f"{at}.{method}.{path}.".encode() + body)
        except (ValueError, InvalidSignature):
            return False
        return True


def new_keys() -> dict[str, str]:
    """A key pair for a new installation: ``python -m app.signing``."""
    pair = Ed25519PrivateKey.generate()
    private = pair.private_bytes(form.Encoding.DER, form.PrivateFormat.PKCS8, form.NoEncryption())
    public = pair.public_key().public_bytes(form.Encoding.DER, form.PublicFormat.SubjectPublicKeyInfo)
    return {"private": base64.b64encode(private).decode(), "public": base64.b64encode(public).decode()}


if __name__ == "__main__":
    print(json.dumps(new_keys(), indent=2))
