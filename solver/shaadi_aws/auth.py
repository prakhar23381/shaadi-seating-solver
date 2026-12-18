"""Who is calling? A demo sandbox token, or a planner's Cognito token.

  sandbox  "sbx_..." (random, stored only as a SHA-256 hash, expires after 24 h) -> may touch exactly one event
  planner  Cognito ID or access token (RS256, verified against the user pool's JWKS) -> may touch events they own

Used by the HTTP API Lambda authorizer (simple responses, cached by API Gateway) and by the WebSocket $connect
handler, where browsers can only pass the token as a query parameter.
"""
from __future__ import annotations

import os

from .store import Store

_jwks = None


def _jwk_client():
    global _jwks
    if _jwks is None:
        import jwt
        region = os.environ.get("AWS_REGION", "ap-south-1")
        url = f"https://cognito-idp.{region}.amazonaws.com/{os.environ['USER_POOL_ID']}/.well-known/jwks.json"
        _jwks = jwt.PyJWKClient(url, cache_keys=True)
    return _jwks


def verify_cognito(token: str, jwk_client=None, pool_id: str | None = None, client_id: str | None = None,
                   region: str | None = None) -> dict | None:
    import jwt
    pool_id = pool_id or os.environ.get("USER_POOL_ID")
    client_id = client_id or os.environ.get("USER_POOL_CLIENT_ID")
    region = region or os.environ.get("AWS_REGION", "ap-south-1")
    if not pool_id:
        return None
    try:
        key = (jwk_client or _jwk_client()).get_signing_key_from_jwt(token).key
        claims = jwt.decode(token, key, algorithms=["RS256"],
                            issuer=f"https://cognito-idp.{region}.amazonaws.com/{pool_id}",
                            options={"verify_aud": False, "require": ["exp", "iss", "sub", "token_use"]})
    except Exception:
        return None
    use = claims.get("token_use")
    if use == "id" and claims.get("aud") != client_id:
        return None
    if use == "access" and claims.get("client_id") != client_id:
        return None
    if use not in ("id", "access"):
        return None
    return claims


def identify(token: str | None, store: Store, jwk_client=None) -> dict | None:
    """{"kind": "sandbox", "principal": ..., "event": id} or {"kind": "planner", "principal": sub}."""
    if not token:
        return None
    token = token.removeprefix("Bearer ").strip()
    if token.startswith("sbx_"):
        eid = store.resolve_token(token)
        return {"kind": "sandbox", "principal": f"sandbox:{eid}", "event": eid} if eid else None
    claims = verify_cognito(token, jwk_client)
    if claims:
        return {"kind": "planner", "principal": claims["sub"], "event": "",
                "email": claims.get("email", "")}
    return None


_store: Store | None = None


def authorizer(event, context=None) -> dict:
    """HTTP API Lambda authorizer (payload 2.0, simple response)."""
    global _store
    _store = _store or Store()
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    who = identify(headers.get("authorization"), _store)
    if not who:
        return {"isAuthorized": False}
    return {"isAuthorized": True, "context": who}
