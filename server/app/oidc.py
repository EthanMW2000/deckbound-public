"""Optional OpenID Connect (Authorization Code + PKCE) login helper."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote_plus, urlencode

import httpx

from . import features

STATE_COOKIE = "deckbound_oidc_state"
EXCHANGE_COOKIE = "deckbound_oidc_exchange"
STATE_TTL_SECONDS = 600
EXCHANGE_TTL_SECONDS = 60
DISCOVERY_TTL_SECONDS = 3600
MAX_PENDING = 200


class OidcError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    client_id: str
    client_secret: str
    display_name: str
    user_map: dict[str, str]
    redirect_uri: str | None


def load_config() -> OidcConfig | None:
    if not features.oidc_enabled():
        return None
    issuer = os.environ.get("OIDC_ISSUER", "").strip().rstrip("/")
    client_id = os.environ.get("OIDC_CLIENT_ID", "").strip()
    client_secret = os.environ.get("OIDC_CLIENT_SECRET", "").strip()
    if not (issuer and client_id and client_secret):
        return None
    user_map: dict[str, str] = {}
    for item in os.environ.get("OIDC_USER_MAP", "").split(","):
        item = item.strip()
        if "=" in item:
            src, dst = item.split("=", 1)
            src, dst = src.strip().lower(), dst.strip()
            if src and dst:
                user_map[src] = dst
    display_name = os.environ.get("OIDC_DISPLAY_NAME", "").strip() or "SSO"
    redirect_uri = os.environ.get("OIDC_REDIRECT_URI", "").strip() or None
    return OidcConfig(
        issuer=issuer,
        client_id=client_id,
        client_secret=client_secret,
        display_name=display_name,
        user_map=user_map,
        redirect_uri=redirect_uri,
    )


_discovery_cache: dict[str, tuple[dict[str, Any], float]] = {}
_pending_states: dict[str, tuple[str, float]] = {}
_exchange_codes: dict[str, tuple[str, float]] = {}


def clear_state() -> None:
    _discovery_cache.clear()
    _pending_states.clear()
    _exchange_codes.clear()


def _prune_expired(store: dict[str, tuple[str, float]], now: float) -> None:
    expired = [k for k, (_, exp) in store.items() if exp <= now]
    for k in expired:
        store.pop(k, None)


async def fetch_discovery(issuer: str) -> dict[str, Any]:
    now = time.monotonic()
    cached = _discovery_cache.get(issuer)
    if cached and cached[1] > now:
        return cached[0]
    url = f"{issuer}/.well-known/openid-configuration"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            r = await client.get(url)
            r.raise_for_status()
            doc = r.json()
    except Exception as exc:
        raise OidcError("discovery_failed", "Could not reach SSO provider.") from exc
    for key in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
        if not isinstance(doc.get(key), str) or not doc[key]:
            raise OidcError("discovery_failed", "SSO provider configuration is incomplete.")
    _discovery_cache[issuer] = (doc, now + DISCOVERY_TTL_SECONDS)
    return doc


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def start_flow() -> tuple[str, str]:
    now = time.monotonic()
    _prune_expired(_pending_states, now)
    if len(_pending_states) >= MAX_PENDING:
        raise OidcError("too_many_requests", "Too many pending SSO sign-ins; try again shortly.")
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    _pending_states[state] = (verifier, now + STATE_TTL_SECONDS)
    return state, _pkce_challenge(verifier)


def build_authorize_url(
    authorization_endpoint: str,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
) -> str:
    params = urlencode({
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": "openid profile email",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    })
    sep = "&" if "?" in authorization_endpoint else "?"
    return f"{authorization_endpoint}{sep}{params}"


def consume_state(state: str | None, cookie_state: str | None) -> str:
    if not state or not cookie_state or not hmac.compare_digest(state, cookie_state):
        raise OidcError("invalid_state", "SSO sign-in expired or did not match this browser. Try again.")
    entry = _pending_states.pop(state, None)
    if not entry or entry[1] <= time.monotonic():
        raise OidcError("invalid_state", "SSO sign-in expired. Try again.")
    return entry[0]


async def exchange_code(
    cfg: OidcConfig,
    code: str,
    code_verifier: str,
    redirect_uri: str,
) -> dict[str, Any]:
    doc = await fetch_discovery(cfg.issuer)
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            tok = await client.post(
                doc["token_endpoint"],
                auth=(quote_plus(cfg.client_id), quote_plus(cfg.client_secret)),
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": code_verifier,
                },
            )
            tok.raise_for_status()
            access_token = tok.json().get("access_token")
            if not isinstance(access_token, str) or not access_token:
                raise OidcError("token_failed", "SSO token exchange failed.")
            ui = await client.get(
                doc["userinfo_endpoint"],
                headers={"Authorization": f"Bearer {access_token}"},
            )
            ui.raise_for_status()
            info = ui.json()
            if not isinstance(info, dict):
                raise OidcError("userinfo_failed", "SSO userinfo response was invalid.")
            return info
    except OidcError:
        raise
    except Exception as exc:
        raise OidcError("token_failed", "SSO sign-in could not be completed.") from exc


def resolve_username(cfg: OidcConfig, userinfo: dict[str, Any]) -> str | None:
    raw = userinfo.get("preferred_username") or userinfo.get("sub")
    if not isinstance(raw, str) or not raw.strip():
        return None
    name = raw.strip()
    return cfg.user_map.get(name.lower(), name)


def create_exchange_code(user_id: str) -> str:
    now = time.monotonic()
    _prune_expired(_exchange_codes, now)
    if len(_exchange_codes) >= MAX_PENDING:
        raise OidcError("too_many_requests", "Too many pending SSO sign-ins; try again shortly.")
    code = secrets.token_urlsafe(32)
    _exchange_codes[code] = (user_id, now + EXCHANGE_TTL_SECONDS)
    return code


def consume_exchange_code(code: str, cookie_code: str | None) -> str | None:
    if not code or not cookie_code or not hmac.compare_digest(code, cookie_code):
        return None
    entry = _exchange_codes.pop(code, None)
    if not entry or entry[1] <= time.monotonic():
        return None
    return entry[0]
