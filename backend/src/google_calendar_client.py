"""サービスアカウントで共有 Google カレンダーの予定を作成・照合する。"""

import asyncio
import base64
import json
import time
from typing import Any
from urllib.parse import quote, urlencode

TOKEN_URL = "https://oauth2.googleapis.com/token"
CALENDARS_URL = "https://www.googleapis.com/calendar/v3/calendars"
SCOPE = "https://www.googleapis.com/auth/calendar.events"


class CalendarError(Exception):
    """運営に表示できる理由だけを持ち、認証情報や生のレスポンスは含めない。"""

    def __init__(self, reason: str, *, retryable: bool = False):
        super().__init__(reason)
        self.retryable = retryable


def _encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


async def _assertion(credentials: str) -> str:
    from js import Object, Uint8Array, crypto
    from pyodide.ffi import to_js

    account = json.loads(credentials)
    now = int(time.time())
    claims = {"iss": account["client_email"], "scope": SCOPE, "aud": TOKEN_URL, "iat": now, "exp": now + 3600}
    header = _encode(b'{"alg":"RS256","typ":"JWT"}')
    payload = f"{header}.{_encode(json.dumps(claims).encode())}"
    pem = account["private_key"].strip().removeprefix("-----BEGIN PRIVATE KEY-----").removesuffix(
        "-----END PRIVATE KEY-----"
    )
    algorithm = "RSASSA-PKCS1-v1_5"
    key = await crypto.subtle.importKey(
        "pkcs8", to_js(base64.b64decode(pem)),
        to_js({"name": algorithm, "hash": "SHA-256"}, dict_converter=Object.fromEntries),
        False, to_js(["sign"]),
    )
    signature = await crypto.subtle.sign(algorithm, key, to_js(payload.encode("ascii")))
    return f"{payload}.{_encode(bytes(Uint8Array.new(signature).to_py()))}"


async def _request(url: str, **options) -> tuple[int, dict]:
    from workers import fetch

    try:
        response = await asyncio.wait_for(fetch(url, redirect="manual", **options), 10)
        body = await asyncio.wait_for(response.text(), 10)
    except Exception:
        raise CalendarError("Google との通信に失敗しました", retryable=True) from None
    try:
        data = json.loads(body)
    except ValueError:
        data = {}
    return response.status, data if isinstance(data, dict) else {}


def _check_status(status: int, data: dict, operation: str) -> None:
    if 200 <= status < 300:
        return
    error = data.get("error")
    reasons = error.get("errors", []) if isinstance(error, dict) else []
    limited = status == 403 and any(
        item.get("reason") in ("rateLimitExceeded", "userRateLimitExceeded")
        for item in reasons if isinstance(item, dict)
    )
    raise CalendarError(f"Google {operation} HTTP {status}", retryable=limited or status in (408, 429) or status >= 500)


class GoogleCalendarClient:
    def __init__(self, calendar_id: str, credentials: str):
        self._url = f"{CALENDARS_URL}/{quote(calendar_id, safe='')}/events"
        self._credentials = credentials
        self._token = None

    async def _access_token(self) -> str:
        # クライアントの寿命は Cron 1回分。送信対象がある場合だけ認証する。
        if not self._token:
            try:
                assertion = await _assertion(self._credentials)
            except Exception:
                raise CalendarError("サービスアカウントの鍵を確認してください") from None
            status, data = await _request(
                TOKEN_URL, method="POST", headers={"Content-Type": "application/x-www-form-urlencoded"},
                body=urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": assertion}),
            )
            _check_status(status, data, "認証")
            if not isinstance(data.get("access_token"), str) or not data["access_token"]:
                raise CalendarError("認証結果を読み取れません", retryable=True)
            self._token = data["access_token"]
        return self._token

    async def ensure_event(self, event: dict[str, Any], *, retry: bool) -> str:
        """再送前と ID 重複時は同じ予定を取得する。照合に失敗した場合は新規作成しない。"""
        headers = {"Authorization": f"Bearer {await self._access_token()}"}
        event_url = f"{self._url}/{quote(event['id'], safe='')}"
        if retry:
            status, data = await _request(event_url, headers=headers)
            if status != 404:
                return _event_link(status, data, event["id"])

        status, data = await _request(
            self._url, method="POST", headers={**headers, "Content-Type": "application/json"},
            body=json.dumps(event),
        )
        if status == 409:
            status, data = await _request(event_url, headers=headers)
            if status == 404:
                raise CalendarError("重複した予定をまだ取得できません", retryable=True)
        return _event_link(status, data, event["id"])


def _event_link(status: int, data: dict, event_id: str) -> str:
    _check_status(status, data, "予定の登録・照合")
    if data.get("status") == "cancelled":
        raise CalendarError("Google 側で削除された予定です")
    link = data.get("htmlLink")
    if data.get("id") != event_id or not isinstance(link, str) or not link.startswith("https://"):
        raise CalendarError("登録結果を確認できません", retryable=True)
    return link
