"""対面活動の当日案内を日本時間10時に Discord へ投稿する。

毎分の Cron から呼び出し、10時から CATCH_UP の間だけ当日の対面活動を調べて通知を予約する。
通知 ID は活動と開催日から決まるため、何度呼び出しても同じ活動・開催日の通知は1件だけになる。
10時ちょうどの実行が失敗しても、時間内の後の実行で予約できる。
予約した通知は dispatch_due_notifications が投稿し、失敗時は再送する。
出欠のリアクションと集計は services.activity_attendance が行う。
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import store
from schemas import JST
from services.activity_attendance import GUIDE, TITLE_LABEL, fit_content, register_poll
from services.discord_notifications import enqueue_notification, notification_ref, utc_text

NOTIFY_TIME = time(10, 0)
# 10時の実行が動かなかった場合に、後の実行で予約できる時間。
CATCH_UP = timedelta(hours=1)


def notification_id(activity_id: str, local_date: str) -> str:
    return f"activity:{activity_id}:day_of:{local_date}"


async def register_posted_polls(db: Any, now: datetime) -> None:
    """その日の予約済み・投稿済みの当日案内を出欠の対象に登録する。登録済みの案内は変えない。

    出欠の機能を入れる前（日本時間11時以降の導入など）に予約した案内も、
    保存済みのメッセージ ID の投稿に対してリアクションの付与と集計を行えるようにする。
    """
    today = now.astimezone(JST).date().isoformat()
    # notification_id の形式（activity:{活動ID}:day_of:{開催日}）で、その日の案内を選ぶ。
    suffix = f":day_of:{today}"
    await db.prepare("""
        INSERT INTO activity_attendance_polls (notification_id, event_date, reaction_next_attempt_at)
        SELECT id, ?, ? FROM discord_notifications
        WHERE substr(id, 1, 9) = 'activity:' AND substr(id, -length(?)) = ?
        ON CONFLICT (notification_id) DO NOTHING
    """).bind(today, utc_text(now), suffix, suffix).run()


def notify_at(local_date: date) -> datetime:
    """その日の案内を投稿する時刻（日本時間10時）。"""
    return datetime.combine(local_date, NOTIFY_TIME, tzinfo=JST)


def _time_range(starts_at: datetime | None, ends_at: datetime | None) -> str:
    if starts_at is None:
        return "未定"
    start = starts_at.astimezone(JST).strftime("%H:%M")
    if ends_at is None:
        return f"{start}〜"
    return f"{start}〜{ends_at.astimezone(JST).strftime('%H:%M')}"


def _venue(location: dict[str, Any] | None) -> str:
    if not location:
        return "未定"
    return f"{location['venue']}号館 {location['room']}号室"


def message_payload(item: dict[str, Any], occurrence: dict[str, Any]) -> dict[str, Any]:
    """Discord に投稿する当日案内の本文。"""
    lines = [
        "**本日の対面活動のお知らせ**",
        f"{TITLE_LABEL}{item['title']}",
        f"時刻: {_time_range(occurrence['starts_at'], occurrence['ends_at'])}",
        f"会場: {_venue(item['location'])}",
        GUIDE,
    ]
    return {"content": "\n".join(lines)}


async def todays_activities(env: Any, today: date) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """月間活動一覧の取得処理を使い、当日開催の確定済みの対面活動と当日の開催日を返す。"""
    month = await store.list_month_activities(env, today.strftime("%Y-%m"))
    today_text = today.isoformat()
    return [
        (item, occurrence)
        for item in month["items"]
        if item["kind"] == "activity" and item["status"] == "confirmed"
        for occurrence in item["occurrences"]
        if occurrence["date"] == today_text
    ]


async def cancel_deleted_activity_notices(env: Any, local_date: date) -> None:
    """その日の当日案内のうち、予定が削除された未送信の予約を取り消す。

    予定の削除は未送信の案内を同じバッチで取り消す。この関数は、削除より前に予定を取得した
    Cron が削除の後に予約した場合に備えて、予約の後に呼び出す。
    """
    suffix = f":day_of:{local_date.isoformat()}"
    await env.DB.prepare("""
        DELETE FROM discord_notifications
        WHERE id LIKE 'activity:%' AND substr(id, -length(?1)) = ?1 AND status = 'pending'
          AND NOT EXISTS (SELECT 1 FROM activities AS a WHERE 'activity:' || a.id || ?1 = discord_notifications.id)
    """).bind(suffix).run()


async def enqueue_day_of_activity_notifications(env: Any, now: datetime | None = None) -> int:
    """日本時間10時から CATCH_UP の間なら、当日の対面活動の案内を予約する。

    新しく予約した件数を返す。時間外や対象の活動がない場合は0。
    """
    current = (now or datetime.now(UTC)).astimezone(JST)
    send_at = notify_at(current.date())
    if not send_at <= current < send_at + CATCH_UP:
        return 0
    created = 0
    for item, occurrence in await todays_activities(env, current.date()):
        key = notification_id(item["id"], occurrence["date"])
        try:
            # 出欠の件数を書き込んでも上限に収まるよう、長い活動名は末尾を省略する。
            content = fit_content(message_payload(item, occurrence)["content"], notification_ref(key))
            payload = {"content": content}
            if await enqueue_notification(env, key, payload, send_at):
                created += 1
            # 予約済みの通知にも登録する（登録済みなら何もしない）。
            await register_poll(env.DB, key, current.date(), send_at)
        except ValueError as exc:
            # 1件の不備（本文が長すぎるなど）で他の活動の案内を止めない。
            print(f"discord: 当日案内 {item['id']} を予約できませんでした: {exc}")
    await cancel_deleted_activity_notices(env, current.date())
    return created
