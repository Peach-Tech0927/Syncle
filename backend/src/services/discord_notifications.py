"""Discord 通知の予約、定期送信、再送。

二重送信を防ぐ仕組み:
- 送信前に D1 の条件付き UPDATE で通知を1件ずつ確保する。D1 は文を1つずつ実行するため、
  Cron が重複して動いても同じ通知を確保できるのは1つの実行だけになる。
- 確保した実行は lease_token を持ち、結果の保存も同じトークンを条件に行う。
- Discord には通知 ID から作った nonce と enforce_nonce を送る。数分以内の再送なら、
  Discord は新しく投稿せず既存のメッセージを返す。
- 本文の末尾に通知固有の識別子の行（`-# 通知 xxxxxxxxxxxx`）を加えて投稿する。
- タイムアウトなどで投稿されたか分からない場合は uncertain_since に時刻を残す。以後の再試行では、
  投稿する前にその時刻以降の Bot のメッセージから識別子が一致するものを探し、見つかればその
  メッセージ ID を保存する。nonce の有効期間を過ぎた再試行でも二重に投稿しない。
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any, Protocol
from uuid import uuid4

from discord_client import MAX_CONTENT_LENGTH, FindResult, NotFound, Posted, PostResult, Retryable, tagged

MAX_ATTEMPTS = 6
# 処理中のまま止まった通知を再び送信できるようにするまでの時間。
LEASE = timedelta(minutes=2)
BATCH_LIMIT = 20
# 照合する範囲を、最初に結果が不明になった送信より少し前から始める（時計のずれ対策）。
LOOKUP_MARGIN = timedelta(minutes=1)


class DiscordApi(Protocol):
    async def post_message(self, channel_id: str, payload: dict[str, Any], nonce: str) -> PostResult: ...

    async def find_message(self, channel_id: str, ref: str, since: datetime) -> FindResult: ...


def utc_text(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def discord_nonce(notification_id: str) -> str:
    """通知ごとに固定の nonce（Discord の上限の25文字）を作る。"""
    return sha256(notification_id.encode()).hexdigest()[:25]


def notification_ref(notification_id: str) -> str:
    """本文に載せる通知固有の識別子。"""
    return discord_nonce(notification_id)[:12]


def retry_delay(attempt_count: int) -> timedelta:
    """1, 2, 4, 8, 16 分後に再試行する。"""
    return timedelta(minutes=2 ** max(attempt_count - 1, 0))


def _setting(env: Any, name: str) -> str:
    value = getattr(env, name, None)
    return value if isinstance(value, str) else ""


def notification_statement(
    db: Any, notification_id: str, channel_id: str, payload: dict[str, Any], send_at: datetime,
    activity_id: str | None = None,
) -> Any:
    """通知を予約する文を作る。他の登録と同じ一括処理に含めると、登録と予約が同時に確定する。

    同じ ID の通知が登録済みなら何もしない（RETURNING の結果が空になる）。
    activity_id を指定すると、その予定が残っている場合だけ予約する。予定の確認と予約を同じ文で
    行うため、予定の削除と並行しても削除済みの予定の通知は残らない。
    """
    if not notification_id or not payload:
        raise ValueError("notification_id と payload は必須です")
    if not channel_id:
        raise ValueError("投稿先のチャンネルがありません。DISCORD_CHANNEL_ID を設定してください")
    if len(tagged(payload, notification_ref(notification_id))["content"]) > MAX_CONTENT_LENGTH:
        raise ValueError("本文が長すぎます（識別子の行を含めて2000文字まで）")
    scheduled = utc_text(send_at)
    values = (notification_id, channel_id, json.dumps(payload, ensure_ascii=False), scheduled, scheduled)
    if activity_id is not None:
        return db.prepare("""
            INSERT INTO discord_notifications
                (id, channel_id, payload_json, send_at, status, attempt_count, next_attempt_at)
            SELECT ?, ?, ?, ?, 'pending', 0, ?
            WHERE EXISTS (SELECT 1 FROM activities WHERE id = ?)
            ON CONFLICT (id) DO NOTHING
            RETURNING id
        """).bind(*values, activity_id)
    return db.prepare("""
        INSERT INTO discord_notifications
            (id, channel_id, payload_json, send_at, status, attempt_count, next_attempt_at)
        VALUES (?, ?, ?, ?, 'pending', 0, ?)
        ON CONFLICT (id) DO NOTHING
        RETURNING id
    """).bind(*values)


async def enqueue_notification(
    env: Any, notification_id: str, payload: dict[str, Any], send_at: datetime,
    channel_id: str | None = None, activity_id: str | None = None,
) -> bool:
    """通知を予約する。同じ ID の通知が登録済みなら何もせず False を返す。

    activity_id を指定すると、その予定が削除済みの場合も予約せず False を返す。

    notification_id は呼び出し側が通知の内容から決める（例 `activity:{activity_id}:published`）。
    payload は Discord の Create Message の本文（content、embeds など）。
    channel_id を省略すると、Worker の設定 DISCORD_CHANNEL_ID のチャンネルに投稿する。
    投稿先は予約時に保存するため、設定を変えても予約済みの通知の投稿先は変わらない。
    """
    channel = channel_id or _setting(env, "DISCORD_CHANNEL_ID")
    statement = notification_statement(env.DB, notification_id, channel, payload, send_at, activity_id)
    return await statement.first() is not None


async def _claim(db, now: datetime):
    """送信時刻を迎えた通知を1件確保する。確保できなければ None。"""
    current = utc_text(now)
    return await db.prepare("""
        UPDATE discord_notifications
        SET status = 'sending', lease_token = ?, next_attempt_at = ?,
            attempt_count = attempt_count + 1,
            -- 処理中のまま期限が切れた通知は、前回の送信が投稿済みかどうか分からない。
            uncertain_since = CASE
                WHEN status = 'sending' THEN COALESCE(
                    uncertain_since, strftime('%Y-%m-%dT%H:%M:%SZ', next_attempt_at, ?)
                )
                ELSE uncertain_since
            END
        WHERE id = (
            SELECT id FROM discord_notifications
            WHERE status IN ('pending', 'sending') AND next_attempt_at <= ?
            ORDER BY next_attempt_at, id
            LIMIT 1
        )
          AND status IN ('pending', 'sending') AND next_attempt_at <= ?
        RETURNING id, channel_id, payload_json, attempt_count, lease_token, uncertain_since
    """).bind(
        uuid4().hex, utc_text(now + LEASE), f"-{int(LEASE.total_seconds())} seconds", current, current,
    ).first()


async def _run(db, sql: str, *values) -> None:
    await db.prepare(sql).bind(*values).run()


async def _record(db, job, result: PostResult, started: datetime, now: datetime) -> None:
    if isinstance(result, Posted):
        await _run(db, """
            UPDATE discord_notifications
            SET status = 'sent', discord_message_id = ?, sent_at = ?,
                next_attempt_at = NULL, lease_token = NULL, last_error = NULL
            WHERE id = ? AND lease_token = ?
        """, result.message_id, utc_text(now), job.id, job.lease_token)
        return
    if isinstance(result, Retryable) and result.uncertain:
        # 照合の起点は、最初に結果が不明になった送信の開始時刻のまま残す。
        await _run(db, """
            UPDATE discord_notifications
            SET uncertain_since = COALESCE(uncertain_since, ?)
            WHERE id = ? AND lease_token = ?
        """, utc_text(started), job.id, job.lease_token)
    if isinstance(result, Retryable) and job.attempt_count < MAX_ATTEMPTS:
        delay = retry_delay(job.attempt_count)
        if result.retry_after is not None:
            delay = max(timedelta(seconds=result.retry_after), timedelta(seconds=1))
        await _run(db, """
            UPDATE discord_notifications
            SET status = 'pending', next_attempt_at = ?, lease_token = NULL, last_error = ?
            WHERE id = ? AND lease_token = ?
        """, utc_text(now + delay), result.reason, job.id, job.lease_token)
        return
    await _run(db, """
        UPDATE discord_notifications
        SET status = 'failed', next_attempt_at = NULL, lease_token = NULL, last_error = ?
        WHERE id = ? AND lease_token = ?
    """, result.reason, job.id, job.lease_token)


async def _deliver(api: DiscordApi, job, payload: dict[str, Any]) -> PostResult:
    ref = notification_ref(job.id)
    if job.uncertain_since:
        found = await api.find_message(
            job.channel_id, ref, _parse_utc(job.uncertain_since) - LOOKUP_MARGIN
        )
        if not isinstance(found, NotFound):
            return found  # 投稿済み、または照合できないため今回は投稿しない
    return await api.post_message(job.channel_id, tagged(payload, ref), discord_nonce(job.id))


async def dispatch_due_notifications(
    db, api: DiscordApi, now: Callable[[], datetime] = lambda: datetime.now(UTC),
    limit: int = BATCH_LIMIT,
) -> dict[str, int]:
    """送信時刻を迎えた通知を投稿し、結果を保存する。Cron から呼び出す。"""
    counts = {"sent": 0, "retrying": 0, "failed": 0}
    for _ in range(limit):
        started = now()
        job = await _claim(db, started)
        if job is None:
            break
        try:
            result = await _deliver(api, job, json.loads(job.payload_json))
        except Exception as exc:  # noqa: BLE001 - 1件の失敗で残りの通知を止めない
            result = Retryable(f"送信処理でエラーが発生しました: {exc}", uncertain=True)
        try:
            await _record(db, job, result, started, now())
        except Exception as exc:  # noqa: BLE001 - 保存に失敗した通知を処理中のまま残さない
            # 投稿済みの可能性があるため、次の再試行では投稿前に照合する。
            result = Retryable(f"送信結果を保存できませんでした: {exc}", uncertain=True)
            await _record(db, job, result, started, now())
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
    """再試行の上限に達した通知を、試行回数を戻して再び送信対象にする。

    uncertain_since は残すため、再送前に投稿済みのメッセージを照合する。
    """
    result = await db.prepare("""
        UPDATE discord_notifications
        SET status = 'pending', attempt_count = 0, next_attempt_at = ?
        WHERE id = ? AND status = 'failed'
        RETURNING id
    """).bind(utc_text(now or datetime.now(UTC)), notification_id).first()
    return result is not None
