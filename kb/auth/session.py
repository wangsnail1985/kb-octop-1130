"""Session JWT issue/verify + identity persistence through the mirror table."""

from __future__ import annotations

import time
from typing import Any

import jwt

from kb.auth.identity import Identity
from kb.db.services import Services
from kb.errors import ErrorCode, OctopError

SESSION_TTL_SECONDS = 12 * 3600
_ISSUER = "kb-octop-1130"


def _secret(services: Services) -> str:
    secret = services.config.secret_key
    if secret:
        return secret
    # Dev fallback: derive a stable per-deployment secret so sessions survive
    # restarts without configuration. Production deployments set KB_SECRET_KEY.
    return f"kb-octop-1130:{services.config.data_dir}"


def issue_session(services: Services, identity: Identity) -> str:
    services.users_repo.upsert_from_claims(
        sub=identity.sub,
        name=identity.name,
        role=identity.role,
        company_id=identity.company_id,
        departments=[dict(d) for d in identity.departments],
        company_name=identity.company_name,
    )
    user = services.users_repo.get_by_sub(identity.sub)
    payload: dict[str, Any] = {
        "iss": _ISSUER,
        "sub": identity.sub,
        "name": identity.name,
        "role": identity.role,
        "company_id": identity.company_id,
        "iat": int(time.time()),
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    return jwt.encode(payload, _secret(services), algorithm="HS256")


def verify_session(services: Services, token: str) -> Identity:
    try:
        claims = jwt.decode(
            token,
            _secret(services),
            algorithms=["HS256"],
            issuer=_ISSUER,
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise OctopError(ErrorCode.AUTH_FAILED, "session is invalid or expired") from exc
    user = services.users_repo.get_by_sub(str(claims.get("sub") or ""))
    if user is None:
        raise OctopError(ErrorCode.AUTH_FAILED, "session identity is unknown")
    return Identity(
        sub=user.sub,
        name=user.name,
        role=user.role,
        company_id=user.company_id,
        company_name=user.company_name,
        user_id=user.id,
        departments=user.departments,
    )
