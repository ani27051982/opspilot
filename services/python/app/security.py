# Author: Animesh Kumar Dubey
"""Service identity: callers present a short-lived Keycloak token instead of a shared secret.

Each service signs in with its own client (OAuth 2.0 client credentials). The token must be meant for
this service and carry the realm role that the call needs.
"""

from __future__ import annotations

import threading
import time

import httpx
import jwt
from fastapi import HTTPException, Request


class ServiceAuth:
    """Checks tokens. Without a key address every call is refused, never let through."""

    def __init__(self, jwks_url: str, issuer: str, audience: str, role: str) -> None:
        self.issuer, self.audience, self.role = issuer, audience, role
        self.keys = jwt.PyJWKClient(jwks_url, cache_keys=True, timeout=3) if jwks_url else None

    def verdict(self, authorization: str | None) -> tuple[int, str]:
        if self.keys is None:
            return 503, "service sign-in is not set up"
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return 401, "a service token is required"
        try:
            key = self.keys.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self.audience,
                issuer=self.issuer,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.PyJWKClientConnectionError:
            return 503, "the token keys cannot be fetched"
        except jwt.PyJWTError:
            return 401, "the service token is not valid"
        if self.role not in (claims.get("realm_access") or {}).get("roles", []):
            return 403, f"this needs the role {self.role}"
        return 200, ""

    def __call__(self, request: Request) -> None:
        status, detail = self.verdict(request.headers.get("Authorization"))
        if status != 200:
            raise HTTPException(status, detail)


class ServiceToken:
    """This service's own sign-in. A token is kept until shortly before it ends."""

    def __init__(
        self, url: str, client: str, secret: str, http: httpx.Client | None = None, scope: str | None = None
    ) -> None:
        self.url, self.form = url, {"grant_type": "client_credentials", "client_id": client, "client_secret": secret}
        if scope:
            self.form["scope"] = scope
        self.http = http or httpx.Client(timeout=3)
        self.lock = threading.Lock()
        self.token, self.until = "", 0.0

    def __call__(self) -> str:
        with self.lock:
            if time.monotonic() >= self.until:
                answer = self.http.post(self.url, data=self.form).raise_for_status().json()
                self.token, self.until = answer["access_token"], time.monotonic() + answer["expires_in"] - 20
            return self.token
