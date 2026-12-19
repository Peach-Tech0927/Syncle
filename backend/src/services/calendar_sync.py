"""掲載時に予約した開催日を、共有 Google カレンダーに登録する。"""

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import quote

from google_calendar_client import CalendarError, GoogleCalendarClient
from schemas import JST
from services.discord_notifications import enqueue_notification, utc_text

BATCH_LIMIT = 5
MAX_ATTEMPTS = 6
LEASE = timedelta(minutes=2)


def event_payload(day: Any, event_id: str, origin: str) -> dict:
    detail = f"{origin}/activities/{quote(day.activity_id, safe='')}?date={day.local_date}"
    event = {"id": event_id, "summary": day.title, "description": detail}
    if day.location_json:
        location = json.loads(day.location_json)
        event["location"] = location["venue"]
        if "room" in location:
            event["location"] += f"号館{location['room']}号室"
    if day.starts_at is None:
        tomorrow = date.fromisoformat(day.local_date) + timedelta(days=1)
        event["start"] = {"date": day.local_date}
        event["end"] = {"date": tomorrow.isoformat()}  # Google の終了日は予定に含まれない。
    else:
        for field, value in (("start", day.starts_at), ("end", day.ends_at)):
            local = datetime.fromisoformat(value).astimezone(JST)
            event[field] = {"dateTime": local.isoformat(), "timeZone": "Asia/Tokyo"}
    return event


async def _claim(db, now: datetime):
    # 送信中は次回処理を先送りする。中断しても期限が来れば同じ ID で照合からやり直す。
    # 試行回数は単調に増やし、期限切れの実行が新しい結果を上書きするのを防ぐ。
    return await db.prepare("""
        UPDATE calendar_event_syncs
        SET next_attempt_at = ?, attempt_count = attempt_count + 1
        WHERE occurrence_id = (
            SELECT occurrence_id FROM calendar_event_syncs
            WHERE status = 'pending' AND next_attempt_at <= ?
            ORDER BY next_attempt_at, occurrence_id LIMIT 1
        )
        RETURNING occurrence_id, google_event_id, attempt_count
    """).bind(utc_text(now + LEASE), utc_text(now)).first()


async def _alert(env, job, reason: str, now: datetime) -> None:
    # 一般向け通知のチャンネルには送らない。Google への登録結果は通知の成否に依存しない。
    message = f"共有 Google カレンダーへの登録に失敗しました。開催日 ID: {job.occurrence_id}（{reason}）"
    print(f"calendar: {message}")
    channel = getattr(env, "GOOGLE_CALENDAR_ALERT_CHANNEL_ID", None)
    if channel:
        try:
            await enqueue_notification(
                env, f"calendar:{job.occurrence_id}:failed:{job.attempt_count}",
                {"content": message}, now, channel_id=channel,
            )
        except Exception:
            print("calendar: 運営への通知を予約できませんでした")


async def _record_error(env, job, error: CalendarError, now: datetime) -> None:
    retry = error.retryable and job.attempt_count < MAX_ATTEMPTS
    delay = timedelta(minutes=2 ** (job.attempt_count - 1)) if retry else timedelta()
    saved = await env.DB.prepare("""
        UPDATE calendar_event_syncs
        SET status = ?, last_error = ?, next_attempt_at = CASE WHEN ? THEN ? ELSE NULL END
        WHERE occurrence_id = ? AND attempt_count = ? AND status = 'pending'
        RETURNING occurrence_id
    """).bind(
        "pending" if retry else "failed", str(error), int(retry), utc_text(now + delay),
        job.occurrence_id, job.attempt_count,
    ).first()
    if saved and not retry:
        await _alert(env, job, str(error), now)


async def dispatch_calendar_events(env: Any) -> None:
    calendar_id = getattr(env, "GOOGLE_CALENDAR_ID", None)
    credentials = getattr(env, "GOOGLE_SERVICE_ACCOUNT_JSON", None)
    origin = getattr(env, "APP_ORIGIN", None)
    if not all(isinstance(s, str) and s.strip() for s in (calendar_id, credentials, origin)):
        return  # 未設定のローカル環境などでは、試行回数を消費しない。

    client = GoogleCalendarClient(calendar_id.strip(), credentials)
    for _ in range(BATCH_LIMIT):
        job = await _claim(env.DB, datetime.now(UTC))
        if not job:
            break
        day = await env.DB.prepare("""
            SELECT o.activity_id, o.local_date, o.starts_at, o.ends_at, a.title, a.location_json
            FROM activity_occurrences o JOIN activities a ON a.id = o.activity_id
            WHERE o.id = ?
        """).bind(job.occurrence_id).first()
        if not day:
            continue  # 確保後に掲載が取り消された。
        try:
            event = event_payload(day, job.google_event_id, origin.strip().rstrip("/"))
            link = await client.ensure_event(event, retry=job.attempt_count > 1)
        except CalendarError as error:
            await _record_error(env, job, error, datetime.now(UTC))
        except (ValueError, KeyError, TypeError, OverflowError):
            await _record_error(env, job, CalendarError("開催日時または会場の形式が不正です"), datetime.now(UTC))
        else:
            await env.DB.prepare("""
                UPDATE calendar_event_syncs
                SET status = 'registered', event_url = ?, last_error = NULL, next_attempt_at = NULL
                WHERE occurrence_id = ? AND attempt_count = ? AND status = 'pending'
                RETURNING occurrence_id
            """).bind(link, job.occurrence_id, job.attempt_count).first()
