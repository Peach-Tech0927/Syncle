"""Discord 通知の予約、定期送信、再送。

二重送信を防ぐ仕組み:
- 送信前に D1 の条件付き UPDATE で通知を1件ずつ確保する。D1 は文を1つずつ実行するため、
  Cron が重複して動いても同じ通知を確保できるのは1つの実行だけになる。
- 確保した実行は lease_token を持ち、結果の保存も同じトークンを条件に行う。
- Discord には通知 ID から作った nonce と enforce_nonce を送る。タイムアウト後の再試行が
  数分以内なら、Discord は新しく投稿せず既存のメッセージを返す。
"""

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any, Protocol
from uuid import uuid4

from discord_client import Posted, PostResult, Retryable

MAX_ATTEMPTS = 6
# 処理中のまま止まった通知を再び送信できるようにするまでの時間。Discord の nonce による
# 重複防止が効く数分以内に再試行するため短くする。
LEASE = timedelta(minutes=2)
BATCH_LIMIT = 20


class Sender(Protocol):
    def __call__(self, channel_id: str, payload: dict[str, Any], nonce: str) -> Awaitable[PostResult]: ...


def utc_text(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def discord_nonce(notification_id: str) -> str:
    """通知ごとに固定の nonce（Discord の上限の25文字）を作る。"""
    return sha256(notification_id.encode()).hexdigest()[:25]


def retry_delay(attempt_count: int) -> timedelta:
    """1, 2, 4, 8, 16 分後に再試行する。"""
    return timedelta(minutes=2 ** max(attempt_count - 1, 0))


async def enqueue_notification(
    db, notification_id: str, channel_id: str, payload: dict[str, Any], send_at: datetime,
) -> bool:
    """通知を予約する。同じ ID の通知が登録済みなら何もせず False を返す。

    notification_id は呼び出し側が通知の内容から決める（例 `activity:{activity_id}:published`）。
    payload は Discord の Create Message の本文（content、embeds など）。
    """
    if not notification_id or not channel_id or not payload:
        raise ValueError("notification_id、channel_id、payload は必須です")
    scheduled = utc_text(send_at)
    result = await db.prepare("""
        INSERT INTO discord_notifications
            (id, channel_id, payload_json, send_at, status, attempt_count, next_attempt_at)
        VALUES (?, ?, ?, ?, 'pending', 0, ?)
        ON CONFLICT (id) DO NOTHING
        RETURNING id
    """).bind(notification_id, channel_id, json.dumps(payload, ensure_ascii=False), scheduled, scheduled).first()
    return result is not None


async def _claim(db, now: datetime):
    """送信時刻を迎えた通知を1件確保する。確保できなければ None。"""
    current = utc_text(now)
    return await db.prepare("""
        UPDATE discord_notifications
        SET status = 'sending', lease_token = ?, next_attempt_at = ?,
            attempt_count = attempt_count + 1
        WHERE id = (
            SELECT id FROM discord_notifications
            WHERE status IN ('pending', 'sending') AND next_attempt_at <= ?
            ORDER BY next_attempt_at, id
            LIMIT 1
        )
          AND status IN ('pending', 'sending') AND next_attempt_at <= ?
        RETURNING id, channel_id, payload_json, attempt_count, lease_token
    """).bind(uuid4().hex, utc_text(now + LEASE), current, current).first()


async def _finish(db, sql: str, *values) -> None:
    await db.prepare(sql).bind(*values).run()


async def _record(db, job, result: PostResult, now: datetime) -> None:
    if isinstance(result, Posted):
        await _finish(db, """
            UPDATE discord_notifications
            SET status = 'sent', discord_message_id = ?, sent_at = ?,
                next_attempt_at = NULL, lease_token = NULL, last_error = NULL
            WHERE id = ? AND lease_token = ?
        """, result.message_id, utc_text(now), job.id, job.lease_token)
        return
    if isinstance(result, Retryable) and job.attempt_count < MAX_ATTEMPTS:
        delay = retry_delay(job.attempt_count)
        if result.retry_after is not None:
            delay = max(timedelta(seconds=result.retry_after), timedelta(seconds=1))
        await _finish(db, """
            UPDATE discord_notifications
            SET status = 'pending', next_attempt_at = ?, lease_token = NULL, last_error = ?
            WHERE id = ? AND lease_token = ?
        """, utc_text(now + delay), result.reason, job.id, job.lease_token)
        return
    await _finish(db, """
        UPDATE discord_notifications
        SET status = 'failed', next_attempt_at = NULL, lease_token = NULL, last_error = ?
        WHERE id = ? AND lease_token = ?
    """, result.reason, job.id, job.lease_token)


async def dispatch_due_notifications(
    db, send: Sender, now: Callable[[], datetime] = lambda: datetime.now(UTC),
    limit: int = BATCH_LIMIT,
) -> dict[str, int]:
    """送信時刻を迎えた通知を投稿し、結果を保存する。Cron から呼び出す。"""
    counts = {"sent": 0, "retrying": 0, "failed": 0}
    for _ in range(limit):
        job = await _claim(db, now())
        if job is None:
            break
        try:
            payload = json.loads(job.payload_json)
            result = await send(job.channel_id, payload, discord_nonce(job.id))
        except Exception as exc:  # noqa: BLE001 - 1件の失敗で残りの通知を止めない
            result = Retryable(f"送信処理でエラーが発生しました: {exc}")
        await _record(db, job, result, now())
        if isinstance(result, Posted):
            counts["sent"] += 1
        elif isinstance(result, Retryable) and job.attempt_count < MAX_ATTEMPTS:
            counts["retrying"] += 1
            if result.retry_after is not None:
                break  # レート制限中はこの回の送信を打ち切る
        else:
            counts["failed"] += 1
    return counts


async def retry_failed_notification(db, notification_id: str, now: datetime | None = None) -> bool:
    """再試行の上限に達した通知を、試行回数を戻して再び送信対象にする。"""
    result = await db.prepare("""
        UPDATE discord_notifications
        SET status = 'pending', attempt_count = 0, next_attempt_at = ?
        WHERE id = ? AND status = 'failed'
        RETURNING id
    """).bind(utc_text(now or datetime.now(UTC)), notification_id).first()
    return result is not None

