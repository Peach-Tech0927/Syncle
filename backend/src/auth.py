import base64
import json
import math
import re
import time

from fastapi import Depends, Request, Response

from errors import AccessError
from schemas import Organizer, OrganizerPermissions


def _decode(segment: str) -> bytes:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", segment):
        raise ValueError("Invalid base64url")
    decoded = base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))
    if base64.urlsafe_b64encode(decoded).rstrip(b"=") != segment.encode("ascii"):
        raise ValueError("Non-canonical base64url")
    return decoded


async def _verify_signature(issuer: str, kid: str, data: bytes, signature: bytes) -> bool:
    from js import Object, crypto
    from pyodide.ffi import to_js
    from workers import fetch

    response = await fetch(f"{issuer}/cdn-cgi/access/certs", redirect="manual")
    if not response.ok:
        return False
    certs = await response.json()
    jwk = next((key for key in certs["keys"] if key.get("kid") == kid), None)
    if not jwk or jwk.get("kty") != "RSA" or jwk.get("alg", "RS256") != "RS256":
        return False

    algorithm = "RSASSA-PKCS1-v1_5"
    key = await crypto.subtle.importKey(
        "jwk", to_js(jwk, dict_converter=Object.fromEntries),
        to_js({"name": algorithm, "hash": "SHA-256"}, dict_converter=Object.fromEntries),
        False, to_js(["verify"]),
    )
    return await crypto.subtle.verify(algorithm, key, to_js(signature), to_js(data))


def _timestamp(value) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


async def _verified_email(token: str, issuer: str, audience: str) -> str:
    if not re.fullmatch(r"https://[a-z0-9-]+\.cloudflareaccess\.com", issuer) or not audience:
        raise AccessError(401)

    header, payload, signature = token.split(".")
    metadata = json.loads(_decode(header))
    kid = metadata.get("kid")
    if metadata.get("alg") != "RS256" or not isinstance(kid, str) or not kid or "crit" in metadata:
        raise AccessError(401)

    claims = json.loads(_decode(payload))
    aud = claims.get("aud")
    audiences = aud if isinstance(aud, list) else [aud]
    if claims.get("iss") != issuer or audience not in audiences or not all(
        isinstance(item, str) for item in audiences
    ):
        raise AccessError(401)

    now = time.time()
    expiry = claims.get("exp")
    if not _timestamp(expiry) or expiry <= now:
        raise AccessError(401)
    for name in ("nbf", "iat"):
        if name in claims and (not _timestamp(claims[name]) or claims[name] > now):
            raise AccessError(401)

    email = claims.get("email")
    if not isinstance(email, str) or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise AccessError(401)

    data = f"{header}.{payload}".encode("ascii")
    if not await _verify_signature(issuer, kid, data, _decode(signature)):
        raise AccessError(401)
    return email


async def require_organizer(request: Request, response: Response) -> Organizer:
    # 本人情報・日程・回答を共有キャッシュに残さず、毎回 D1 の現在の権限を確認する。
    response.headers["Cache-Control"] = "private, no-store"
    tokens = request.headers.getlist("Cf-Access-Jwt-Assertion")
    if len(tokens) != 1 or not tokens[0]:
        raise AccessError(401)
    try:
        env = request.scope["env"]
        email = await _verified_email(tokens[0], env.CF_ACCESS_ISSUER, env.CF_ACCESS_AUD)
    except Exception:
        # Fail closed on invalid input, missing bindings or unavailable signing keys.
        raise AccessError(401) from None

    row = await env.DB.prepare(
        "SELECT id, email, access_scheduling FROM organizers WHERE email = ?"
    ).bind(email).first()
    if not row:
        raise AccessError(403)
    return Organizer(
        id=row.id, email=row.email,
        permissions=OrganizerPermissions(access_scheduling=row.access_scheduling == 1),
    )


async def require_scheduling_organizer(organizer: Organizer = Depends(require_organizer)) -> Organizer:
    if not organizer.permissions.access_scheduling:
        raise AccessError(403)
    return organizer
