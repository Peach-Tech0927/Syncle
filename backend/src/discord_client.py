"""Discord の Bot API でチャンネルにメッセージを投稿する。"""

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote

API_BASE = "https://discord.com/api/v10"
TIMEOUT_SECONDS = 10
DISCORD_EPOCH_MS = 1420070400000
PAGE_SIZE = 100
MAX_PAGES = 5


@dataclass(frozen=True)
class Posted:
    """投稿に成功した、または投稿済みのメッセージが見つかった。"""

    message_id: str


@dataclass(frozen=True)
class Retryable:
    """時間をおけば成功する見込みがある失敗。

    uncertain は、Discord が投稿を受理したかどうか分からない（タイムアウト、通信エラー、5xx など）ことを表す。
    """

    reason: str
    retry_after: float | None = None
    uncertain: bool = False


@dataclass(frozen=True)
class Rejected:
    """再試行しても成功しない失敗（トークンや権限、チャンネル ID、本文の誤り）。"""

    reason: str


@dataclass(frozen=True)
class NotFound:
    """照合した範囲に投稿済みのメッセージがない。"""


@dataclass(frozen=True)
class Done:
    """投稿以外の操作（リアクションの付与、取得、編集）に成功した。data は応答の JSON。"""

    data: Any = None


PostResult = Posted | Retryable | Rejected
FindResult = Posted | NotFound | Retryable | Rejected
ActionResult = Done | Retryable | Rejected


def _json(body: str) -> Any:
    try:
        return json.loads(body) if body else None
    except ValueError:
        return None


def _failure(status: int, body: str, data: Any) -> Retryable | Rejected:
    message = data.get("message") if isinstance(data, dict) else None
    reason = f"HTTP {status}: {message or body[:200]}"
    if status == 429:
        retry_after = data.get("retry_after") if isinstance(data, dict) else None
        return Retryable(reason, float(retry_after) if isinstance(retry_after, int | float) else None)
    if status >= 500 or status == 408:
        # 処理の途中で失敗した可能性があるため、投稿されたかどうかは不明として扱う。
        return Retryable(reason, uncertain=True)
    return Rejected(reason)


def _lookup_failure(status: int, body: str, data: Any) -> Retryable | Rejected:
    """照合の失敗。照合は投稿しないため、uncertain は付けない。"""
    if 200 <= status < 300:
        return Retryable(f"HTTP {status}: 応答を読み取れません")
    result = _failure(status, body, data)
    if isinstance(result, Retryable):
        return Retryable(result.reason, result.retry_after)
    return result


def _action_result(status: int, body: str) -> ActionResult:
    """投稿以外の操作の応答を分類する。いずれも繰り返しても結果が変わらない操作のため uncertain は付けない。"""
    data = _json(body)
    if 200 <= status < 300:
        return Done(data)
    result = _failure(status, body, data)
    if isinstance(result, Retryable):
        return Retryable(result.reason, result.retry_after)
    return result


def classify(status: int, body: str) -> PostResult:
    """Create Message の応答を投稿結果に分類する。"""
    data = _json(body)
    if 200 <= status < 300:
        message_id = data.get("id") if isinstance(data, dict) else None
        if isinstance(message_id, str) and message_id:
            return Posted(message_id)
        return Retryable(f"HTTP {status}: メッセージ ID がありません", uncertain=True)
    return _failure(status, body, data)


def message_body(payload: dict[str, Any], nonce: str) -> dict[str, Any]:
    """投稿内容に重複防止の nonce を付ける。メンションは本文で明示したものも通知しない。"""
    return {
        "allowed_mentions": {"parse": []},
        **payload,
        "nonce": nonce,
        "enforce_nonce": True,
    }


def snowflake(value: datetime) -> int:
    """その時刻以降に作られたメッセージを after で取得するための ID。"""
    return max(int(value.timestamp() * 1000) - DISCORD_EPOCH_MS, 0) << 22


MAX_CONTENT_LENGTH = 2000


def marker(ref: str) -> str:
    """通知固有の識別子を示す本文の最終行（Discord の小さな補足テキスト）。"""
    return f"-# 通知 {ref}"


def tagged(payload: dict[str, Any], ref: str) -> dict[str, Any]:
    """本文の末尾に識別子の行を加える。

    Discord はリンクプレビューなどで embeds を書き換えることがあるが、本文は投稿したまま残る。
    """
    content = payload.get("content") or ""
    line = marker(ref)
    return {**payload, "content": f"{content}\n{line}" if content else line}


def has_marker(message: dict[str, Any], ref: str, bot_user_id: str) -> bool:
    """Bot が投稿した、指定の識別子を持つメッセージかどうか。"""
    author = message.get("author")
    if not isinstance(author, dict) or author.get("id") != bot_user_id:
        return False
    content = message.get("content")
    return isinstance(content, str) and content.splitlines()[-1:] == [marker(ref)]


def match_page(messages: Any, ref: str, bot_user_id: str) -> str | None:
    if not isinstance(messages, list):
        return None
    for message in messages:
        if isinstance(message, dict) and has_marker(message, ref, bot_user_id):
            return str(message["id"])
    return None


class DiscordClient:
    def __init__(self, token: str):
        self._token = token
        self._bot_user_id: str | None = None

    async def _request(self, method: str, path: str, body: Any = None) -> tuple[int, str]:
        from workers import fetch

        headers = {"Authorization": f"Bot {self._token}"}
        options: dict[str, Any] = {"method": method, "headers": headers}
        if body is not None:
            headers["Content-Type"] = "application/json"
            options["body"] = json.dumps(body)
        response = await asyncio.wait_for(fetch(f"{API_BASE}{path}", **options), TIMEOUT_SECONDS)
        text = await asyncio.wait_for(response.text(), TIMEOUT_SECONDS)
        return response.status, text

    async def post_message(self, channel_id: str, payload: dict[str, Any], nonce: str) -> PostResult:
        try:
            status, body = await self._request(
                "POST", f"/channels/{channel_id}/messages", message_body(payload, nonce)
            )
        except TimeoutError:
            return Retryable("Discord API がタイムアウトしました", uncertain=True)
        except Exception as exc:  # noqa: BLE001 - 通信エラーは投稿済みかどうか不明なため再試行する
            return Retryable(f"Discord API への接続に失敗しました: {exc}", uncertain=True)
        return classify(status, body)

    async def find_message(self, channel_id: str, ref: str, since: datetime) -> FindResult:
        """since 以降に Bot が投稿した、識別子 ref を持つメッセージを探す。

        チャンネルの「メッセージ履歴を読む」権限が必要。
        """
        try:
            if self._bot_user_id is None:
                status, body = await self._request("GET", "/users/@me")
                data = _json(body)
                if status != 200 or not isinstance(data, dict) or not data.get("id"):
                    return _lookup_failure(status, body, data)
                self._bot_user_id = str(data["id"])
            after = snowflake(since)
            for _ in range(MAX_PAGES):
                status, body = await self._request(
                    "GET", f"/channels/{channel_id}/messages?after={after}&limit={PAGE_SIZE}"
                )
                data = _json(body)
                if status != 200 or not isinstance(data, list):
                    return _lookup_failure(status, body, data)
                if (message_id := match_page(data, ref, self._bot_user_id)) is not None:
                    return Posted(message_id)
                if len(data) < PAGE_SIZE:
                    return NotFound()
                after = max(int(message["id"]) for message in data)
        except TimeoutError:
            return Retryable("投稿済みメッセージの照合がタイムアウトしました")
        except Exception as exc:  # noqa: BLE001
            return Retryable(f"投稿済みメッセージの照合に失敗しました: {exc}")
        return Rejected("照合する範囲のメッセージが多すぎるため、投稿済みか確認できません")

    async def _action(self, method: str, path: str, body: Any = None) -> ActionResult:
        try:
            status, text = await self._request(method, path, body)
        except TimeoutError:
            return Retryable("Discord API がタイムアウトしました")
        except Exception as exc:  # noqa: BLE001
            return Retryable(f"Discord API への接続に失敗しました: {exc}")
        return _action_result(status, text)

    async def add_reaction(self, channel_id: str, message_id: str, emoji: str) -> ActionResult:
        """メッセージに Bot のリアクションを付ける。付与済みでも成功する。

        チャンネルの「リアクションの追加」権限が必要。
        """
        return await self._action(
            "PUT", f"/channels/{channel_id}/messages/{message_id}/reactions/{quote(emoji, safe='')}/@me"
        )

    async def get_message(self, channel_id: str, message_id: str) -> ActionResult:
        """メッセージを取得する。Done.data の reactions に絵文字ごとの件数と Bot 自身が付けたかが入る。"""
        result = await self._action("GET", f"/channels/{channel_id}/messages/{message_id}")
        if isinstance(result, Done) and not isinstance(result.data, dict):
            return Retryable("メッセージの応答を読み取れません")
        return result

    async def edit_message(self, channel_id: str, message_id: str, content: str) -> ActionResult:
        """Bot が投稿したメッセージの本文を書き換える。メンションは通知しない。"""
        return await self._action(
            "PATCH", f"/channels/{channel_id}/messages/{message_id}",
            {"content": content, "allowed_mentions": {"parse": []}},
        )
