"""対面活動の当日案内に出欠のリアクションを付け、件数を元の投稿に表示する。

- 当日案内を予約するときに activity_attendance_polls に1行登録する。
- 毎分の Cron で、投稿済みでリアクションが未付与の案内に「参加」「不参加」のリアクションを付ける。
  リアクションの付与は何度行っても結果が同じため、付与だけ失敗した場合は投稿し直さず、
  保存したメッセージ ID の投稿に対して再試行する。権限不足（403）など 4xx の失敗も、
  権限を直した後に付けられるよう、開催日の間は間隔を空けて再試行し続ける。
- 開催日（日本時間）の間は5分ごとに投稿を取得し、絵文字ごとの件数から Bot 自身の分を除いた件数を
  本文に書き込む。件数は絵文字ごとに数えるため、同じ人が両方を押すとそれぞれ1件になる。
  リアクションの取り消しも次の集計で反映する。件数が前回と同じなら編集しない。
"""

import json
from datetime import date, datetime, timedelta
from typing import Any, Protocol

from discord_client import MAX_CONTENT_LENGTH, ActionResult, Done, Retryable, tagged
from schemas import JST
from services.discord_notifications import notification_ref, retry_delay, utc_text

ATTENDING = "✅"
ABSENT = "❌"
REACTIONS = (ATTENDING, ABSENT)
GUIDE = f"{ATTENDING} 参加 / {ABSENT} 不参加 のリアクションで出欠を教えてください"
TALLY_INTERVAL_MINUTES = 5
# 付与の再試行間隔の上限。1・2・4・8分の後は15分ごとに、開催日が終わるまで再試行する。
MAX_REACTION_RETRY_DELAY = timedelta(minutes=15)
BATCH_LIMIT = 20
# 本文の長さを確認するときに想定する件数の上限（桁数の見積もり用）。
MAX_COUNT_FOR_LENGTH = 99999


class DiscordAttendanceApi(Protocol):
    async def add_reaction(self, channel_id: str, message_id: str, emoji: str) -> ActionResult: ...

    async def get_message(self, channel_id: str, message_id: str) -> ActionResult: ...

    async def edit_message(self, channel_id: str, message_id: str, content: str) -> ActionResult: ...


def tally_line(attending: int, absent: int) -> str:
    return f"出欠: 参加 {attending}件 / 不参加 {absent}件"


def tallied_content(content: str, ref: str, attending: int, absent: int) -> str:
    """予約した本文に件数の行を加え、識別子の行を最後に残した本文。"""
    return tagged({"content": f"{content}\n{tally_line(attending, absent)}"}, ref)["content"]


def check_length(content: str, ref: str) -> None:
    """件数を書き込んでも Discord の上限に収まるか確認する。"""
    if len(tallied_content(content, ref, MAX_COUNT_FOR_LENGTH, MAX_COUNT_FOR_LENGTH)) > MAX_CONTENT_LENGTH:
        raise ValueError("本文が長すぎます（出欠の件数と識別子の行を含めて2000文字まで）")


def count_reactions(message: dict[str, Any]) -> tuple[int, int]:
    """投稿の reactions から、Bot 自身の分を除いた参加・不参加の件数を返す。"""
    counts = dict.fromkeys(REACTIONS, 0)
    reactions = message.get("reactions")
    for reaction in reactions if isinstance(reactions, list) else ():
        emoji = reaction.get("emoji") if isinstance(reaction, dict) else None
        name = emoji.get("name") if isinstance(emoji, dict) else None
        if name not in counts or emoji.get("id"):
            continue
        count = reaction.get("count")
        own = 1 if reaction.get("me") else 0
        counts[name] = max((count if isinstance(count, int) else 0) - own, 0)
    return counts[ATTENDING], counts[ABSENT]


async def register_poll(db, notification_id: str, event_date: date, start_at: datetime) -> None:
    """当日案内の出欠を登録する。登録済みなら何もしない。start_at 以降にリアクションを付ける。"""
    await db.prepare("""
        INSERT INTO activity_attendance_polls (notification_id, event_date, reaction_next_attempt_at)
        VALUES (?, ?, ?)
        ON CONFLICT (notification_id) DO NOTHING
    """).bind(notification_id, event_date.isoformat(), utc_text(start_at)).run()


async def _rows(db, sql: str, *values: Any) -> list[Any]:
    return (await db.prepare(sql).bind(*values).all())["results"]


async def _run(db, sql: str, *values: Any) -> None:
    await db.prepare(sql).bind(*values).run()


async def _react(api: DiscordAttendanceApi, channel_id: str, message_id: str) -> ActionResult:
    for emoji in REACTIONS:
        result = await api.add_reaction(channel_id, message_id, emoji)
        if not isinstance(result, Done):
            return result
    return Done()


async def add_pending_reactions(db, api: DiscordAttendanceApi, now: datetime, limit: int = BATCH_LIMIT) -> int:
    """投稿済みでリアクションが付いていない当日案内にリアクションを付ける。付け終えた件数を返す。

    失敗した案内は回数や応答の種類によらず再試行する。開催日を過ぎた案内には付けない。Cron が重複して動いても、同じリアクションは1つにまとまる。
    """
    rows = await _rows(db, """
        SELECT p.notification_id, p.reaction_attempt_count, n.channel_id, n.discord_message_id
        FROM activity_attendance_polls AS p
        JOIN discord_notifications AS n ON n.id = p.notification_id
        WHERE n.status = 'sent' AND p.reactions_added_at IS NULL
          AND p.reaction_next_attempt_at <= ? AND p.event_date >= ?
        ORDER BY p.reaction_next_attempt_at, p.notification_id
        LIMIT ?
    """, utc_text(now), now.astimezone(JST).date().isoformat(), limit)
    added = 0
    for row in rows:
        try:
            result = await _react(api, row["channel_id"], row["discord_message_id"])
        except Exception as exc:  # noqa: BLE001 - 1件の失敗で他の案内を止めない
            result = Retryable(f"リアクションの付与でエラーが発生しました: {exc}")
        attempts = row["reaction_attempt_count"] + 1
        if isinstance(result, Done):
            added += 1
            await _run(db, """
                UPDATE activity_attendance_polls
                SET reactions_added_at = ?, reaction_attempt_count = ?, reaction_next_attempt_at = NULL,
                    last_error = NULL
                WHERE notification_id = ?
            """, utc_text(now), attempts, row["notification_id"])
            continue
        print(f"discord: {row['notification_id']} にリアクションを付けられませんでした: {result.reason}")
        delay = min(retry_delay(attempts), MAX_REACTION_RETRY_DELAY)
        if isinstance(result, Retryable) and result.retry_after is not None:
            delay = max(timedelta(seconds=result.retry_after), timedelta(seconds=1))
        next_attempt = utc_text(now + delay)
        await _run(db, """
            UPDATE activity_attendance_polls
            SET reaction_attempt_count = ?, reaction_next_attempt_at = ?, last_error = ?
            WHERE notification_id = ?
        """, attempts, next_attempt, result.reason, row["notification_id"])
        if isinstance(result, Retryable) and result.retry_after is not None:
            break  # レート制限中はこの回の付与を打ち切る
    return added


def is_tally_time(scheduled_at: datetime) -> bool:
    return scheduled_at.minute % TALLY_INTERVAL_MINUTES == 0


async def _tally_one(db, api: DiscordAttendanceApi, row: Any, now: datetime) -> ActionResult:
    channel_id, message_id = row["channel_id"], row["discord_message_id"]
    fetched = await api.get_message(channel_id, message_id)
    if not isinstance(fetched, Done):
        return fetched
    attending, absent = count_reactions(fetched.data)
    if (row["attending_count"], row["absent_count"]) != (attending, absent):
        content = json.loads(row["payload_json"]).get("content") or ""
        if GUIDE not in content:
            # 出欠の機能を入れる前に予約・投稿した案内には、件数と一緒に案内の行も加える。
            content = f"{content}\n{GUIDE}"
        ref = notification_ref(row["notification_id"])
        edited = await api.edit_message(channel_id, message_id, tallied_content(content, ref, attending, absent))
        if not isinstance(edited, Done):
            return edited
    await _run(db, """
        UPDATE activity_attendance_polls
        SET attending_count = ?, absent_count = ?, tallied_at = ?
        WHERE notification_id = ?
    """, attending, absent, utc_text(now), row["notification_id"])
    return Done()


async def tally_attendance(db, api: DiscordAttendanceApi, now: datetime) -> int:
    """開催日当日の当日案内の出欠を集計し、件数が変わった投稿を書き換える。集計できた件数を返す。"""
    rows = await _rows(db, """
        SELECT p.notification_id, p.attending_count, p.absent_count,
               n.channel_id, n.discord_message_id, n.payload_json
        FROM activity_attendance_polls AS p
        JOIN discord_notifications AS n ON n.id = p.notification_id
        WHERE n.status = 'sent' AND p.event_date = ?
        ORDER BY p.notification_id
    """, now.astimezone(JST).date().isoformat())
    tallied = 0
    for row in rows:
        try:
            result = await _tally_one(db, api, row, now)
        except Exception as exc:  # noqa: BLE001 - 1件の失敗で他の案内を止めない
            result = Retryable(f"出欠の集計でエラーが発生しました: {exc}")
        if isinstance(result, Done):
            tallied += 1
            continue
        # 次の集計で再び取得するため、ここでは理由を残すだけにする。
        print(f"discord: {row['notification_id']} の出欠を集計できませんでした: {result.reason}")
        await _run(db, "UPDATE activity_attendance_polls SET last_error = ? WHERE notification_id = ?",
                   result.reason, row["notification_id"])
        if isinstance(result, Retryable) and result.retry_after is not None:
            break
    return tallied

