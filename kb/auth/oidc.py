"""OIDC adapter for the external user system (design doc §4.1).

Authorization-code flow: the dashboard redirects to the external login page,
the callback exchanges the code for tokens, and the access token (JWT,
RS256) is verified locally against the external JWKS. When the token lacks
org claims and ``userinfo_fallback`` is on, ``GET {issuer}/api/userinfo``
supplements them.
"""

from __future__ import annotations

import httpx
import jwt
from jwt import PyJWKClient

from kb.auth.identity import Identity, identity_from_claims
from kb.config import OidcConfig
from kb.errors import ErrorCode, OctopError

_TIMEOUT = 15.0


def _well_known(issuer_url: str) -> dict[str, object]:
    url = issuer_url.rstrip("/") + "/.well-known/openid-configuration"
    response = httpx.get(url, timeout=_TIMEOUT)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise RuntimeError("openid-configuration is not a JSON object")
    return data


def authorization_url(oidc: OidcConfig, redirect_uri: str, state: str) -> str:
    """Build the external login redirect (authorization code + state)."""
    if oidc.issuer_url:
        metadata = _well_known(oidc.issuer_url)
        endpoint = metadata.get("authorization_endpoint")
        if isinstance(endpoint, str) and endpoint:
            from urllib.parse import urlencode

            query = urlencode(
                {
                    "response_type": "code",
                    "client_id": oidc.client_id,
                    "redirect_uri": redirect_uri,
                    "scope": "openid profile email",
                    "state": state,
                }
            )
            return f"{endpoint}?{query}"
    # Dev contract: external system exposes a plain authorize endpoint.
    return (
        f"{oidc.issuer_url.rstrip('/')}/oauth/authorize?response_type=code"
        f"&client_id={oidc.client_id}&redirect_uri={redirect_uri}&state={state}"
    )


def _jwks_client(oidc: OidcConfig) -> PyJWKClient:
    url = oidc.jwks_url or oidc.issuer_url.rstrip("/") + "/.well-known/jwks.json"
    return PyJWKClient(url)


def _fetch_userinfo_claims(oidc: OidcConfig, access_token: str) -> dict[str, object]:
    url = oidc.issuer_url.rstrip("/") + "/api/userinfo"
    response = httpx.get(
        url,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) else {}


def exchange_code(oidc: OidcConfig, *, code: str, redirect_uri: str) -> Identity:
    """Exchange the authorization code and verify the returned access token."""
    if oidc.issuer_url:
        metadata = _well_known(oidc.issuer_url)
        token_endpoint = metadata.get("token_endpoint")
    else:
        token_endpoint = None
    if not isinstance(token_endpoint, str) or not token_endpoint:
        token_endpoint = oidc.issuer_url.rstrip("/") + "/oauth/token"
    response = httpx.post(
        token_endpoint,
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": oidc.client_id,
            "client_secret": oidc.client_secret,
        },
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    token_set = response.json()
    access_token = str(token_set.get("access_token") or "")
    if not access_token:
        raise OctopError(ErrorCode.AUTH_FAILED, "token endpoint returned no access_token")
    return verify_access_token(oidc, access_token)


def verify_access_token(oidc: OidcConfig, access_token: str) -> Identity:
    """Verify the RS256 JWT against the external JWKS and map claims."""
    try:
        signing_key = _jwks_client(oidc).get_signing_key_from_jwt(access_token)
        claims = jwt.decode(
            access_token,
            signing_key.key,
            algorithms=["RS256"],
            options={"verify_aud": False, "require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise OctopError(ErrorCode.AUTH_FAILED, "external token verification failed") from exc
    identity = identity_from_claims(dict(claims))
    if oidc.userinfo_fallback and not (identity.company_id or identity.departments):
        supplement = _fetch_userinfo_claims(oidc, access_token)
        merged = {**claims, **{k: v for k, v in supplement.items() if v is not None}}
        identity = identity_from_claims(merged)
    return identity
