"""Discord の Bot API でチャンネルにメッセージを投稿する。"""

import asyncio
import json
from dataclasses import dataclass
from typing import Any

API_BASE = "https://discord.com/api/v10"
TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class Posted:
    """投稿に成功した。"""

    message_id: str


@dataclass(frozen=True)
class Retryable:
    """時間をおけば成功する見込みがある失敗。タイムアウトなど結果が不明な場合も含む。"""

    reason: str
    retry_after: float | None = None


@dataclass(frozen=True)
class Rejected:
    """再試行しても成功しない失敗（トークンや権限、チャンネル ID、本文の誤り）。"""

    reason: str


PostResult = Posted | Retryable | Rejected


def classify(status: int, body: str) -> PostResult:
    """Discord API の応答を投稿結果に分類する。"""
    try:
        data = json.loads(body) if body else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if 200 <= status < 300:
        message_id = data.get("id")
        if isinstance(message_id, str) and message_id:
            return Posted(message_id)
        # 投稿されたかどうか判断できないため、同じ nonce で再試行する。
        return Retryable(f"HTTP {status}: メッセージ ID がありません")
    reason = f"HTTP {status}: {data.get('message') or body[:200]}"
    if status == 429:
        retry_after = data.get("retry_after")
        return Retryable(reason, float(retry_after) if isinstance(retry_after, int | float) else None)
    if status >= 500 or status == 408:
        return Retryable(reason)
    return Rejected(reason)


def message_body(payload: dict[str, Any], nonce: str) -> dict[str, Any]:
    """投稿内容に重複防止の nonce を付ける。メンションは本文で明示したものも通知しない。"""
    return {
        "allowed_mentions": {"parse": []},
        **payload,
        "nonce": nonce,
        "enforce_nonce": True,
    }


class DiscordClient:
    def __init__(self, token: str):
        self._token = token

    async def post_message(self, channel_id: str, payload: dict[str, Any], nonce: str) -> PostResult:
        from workers import fetch

        try:
            response = await asyncio.wait_for(
                fetch(
                    f"{API_BASE}/channels/{channel_id}/messages",
                    method="POST",
                    headers={
                        "Authorization": f"Bot {self._token}",
                        "Content-Type": "application/json",
                    },
                    body=json.dumps(message_body(payload, nonce)),
                ),
                TIMEOUT_SECONDS,
            )
            body = await asyncio.wait_for(response.text(), TIMEOUT_SECONDS)
        except TimeoutError:
            return Retryable("Discord API がタイムアウトしました")
        except Exception as exc:  # noqa: BLE001 - 通信エラーは投稿済みかどうか不明なため再試行する
            return Retryable(f"Discord API への接続に失敗しました: {exc}")
        return classify(response.status, body)
