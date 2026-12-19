"""掲載済みの対面活動・イベントの削除。認可は呼び出し側で行う。

予定と関連行を物理削除し、未送信の Discord 当日案内を取り消す。送信済みの投稿と、
送信中（`sending`）の通知はそのまま残す。対面活動を削除すると、掲載元の候補日は
掲載候補の一覧で未掲載に戻り、もう一度掲載できる。
"""

from services.activity_day_notifications import notification_id
from services.d1 import run_batch

# 当日案内の通知 ID は activity:{activity_id}:day_of:{YYYY-MM-DD}。予定 ID に `_` が含まれるため、
# LIKE ではなく先頭の一致で探す。
CANCEL_DAY_OF_SQL = """
DELETE FROM discord_notifications
WHERE substr(id, 1, length(?1)) = ?1 AND status IN ('pending', 'failed')
"""
# 外部キーの参照元（子テーブル）から順に削除する。
DELETE_SQL = (
    """
    DELETE FROM calendar_event_syncs
    WHERE occurrence_id IN (SELECT id FROM activity_occurrences WHERE activity_id = ?)
    """,
    "DELETE FROM activity_occurrences WHERE activity_id = ?",
    "DELETE FROM activity_notification_jobs WHERE activity_id = ?",
    "DELETE FROM activities WHERE id = ?",
)


def day_of_prefix(activity_id: str) -> str:
    """予定の当日案内に共通する通知 ID の先頭部分。"""
    return notification_id(activity_id, "")


async def delete_activity(db, activity_id: str) -> bool:
    """予定を削除する。予定がなければ何もせず False を返す。"""
    exists = await db.prepare("SELECT id FROM activities WHERE id = ?").bind(activity_id).first()
    if not exists:
        return False
    statements = [db.prepare(CANCEL_DAY_OF_SQL).bind(day_of_prefix(activity_id))]
    statements += [db.prepare(sql).bind(activity_id) for sql in DELETE_SQL]
    await run_batch(db, statements)
    return True
