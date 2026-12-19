"""日程調整の回答受付の開始を日本時間12時に Discord へ投稿する。

受付開始を確定する一括登録に通知の予約を含めるため、調整回が登録されれば通知も必ず1件予約される。
手動開始と自動開始は、どちらも調整回の登録文を作る処理から opened_notification_statement を呼ぶ。
日本時間12時までに開始した回は当日12時、12時を過ぎて開始した回は翌日12時に投稿する。
送信処理の前に skip_closed_cycle_notices で、受付中かつ回答締切前でない回の通知を投稿の対象から外す。
"""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from urllib.parse import urlencode

from schemas import JST, Cycle
from services.discord_notifications import notification_statement, utc_text

NOTIFY_TIME = time(12, 0)
ID_PREFIX = "scheduling:"
ID_SUFFIX = ":opened"
ANSWER_PATH = "/adjust"
WEEKDAYS = "月火水木金土日"


@dataclass(frozen=True)
class NoticeSettings:
    """通知の予約に使う Worker の設定。"""

    channel_id: str
    app_origin: str


def _setting(env: Any, name: str) -> str:
    value = getattr(env, name, None)
    return value.strip() if isinstance(value, str) else ""


def settings(env: Any) -> NoticeSettings | None:
    """DISCORD_CHANNEL_ID と APP_ORIGIN が揃っていれば通知の設定を返す。

    どちらかが未設定の環境（ローカルや CI）では通知を予約せず、受付開始だけを行う。
    """
    channel_id, app_origin = _setting(env, "DISCORD_CHANNEL_ID"), _setting(env, "APP_ORIGIN")
    if not channel_id or not app_origin:
        print("discord: DISCORD_CHANNEL_ID または APP_ORIGIN が未設定のため、受付開始の通知を予約しません")
        return None
    return NoticeSettings(channel_id, app_origin.rstrip("/"))


def notification_id(cycle_id: str) -> str:
    return f"{ID_PREFIX}{cycle_id}{ID_SUFFIX}"


def notify_at(opened_at: datetime) -> datetime:
    """受付開始の日時から投稿日時を決める。12時ちょうどまでの開始は当日、それ以降は翌日の12時。"""
    local = opened_at.astimezone(JST)
    noon = datetime.combine(local.date(), NOTIFY_TIME, tzinfo=JST)
    return noon if local <= noon else noon + timedelta(days=1)


def answer_url(app_origin: str, cycle_id: str) -> str:
    """回答画面の URL。運営画面は Cloudflare Access のログイン後に同じ URL へ戻る。"""
    return f"{app_origin}{ANSWER_PATH}?{urlencode({'cycle': cycle_id})}"


def _deadline_text(deadline: datetime) -> str:
    local = deadline.astimezone(JST)
    return f"{local.month}月{local.day}日（{WEEKDAYS[local.weekday()]}）{local:%H:%M}"


def message_payload(cycle: Cycle, app_origin: str) -> dict[str, Any]:
    """Discord に投稿する本文。URL を <> で囲み、ログイン画面のリンクプレビューを出さない。"""
    lines = [
        "**日程調整の回答受付が始まりました**",
        f"対象: {cycle.title}",
        f"回答締切: {_deadline_text(cycle.answer_deadline_at)}",
        f"回答はこちら: <{answer_url(app_origin, cycle.id)}>",
    ]
    return {"content": "\n".join(lines)}


def opened_notification_statement(
    db: Any, notice: NoticeSettings | None, cycle: Cycle, opened_at: datetime,
) -> Any | None:
    """受付開始の通知を予約する文。調整回を登録する一括処理に加える。設定がなければ None。"""
    if notice is None:
        return None
    return notification_statement(
        db, notification_id(cycle.id), notice.channel_id, message_payload(cycle, notice.app_origin),
        notify_at(opened_at),
    )


# 受付中かつ回答締切前の調整回がない受付開始の通知を、投稿せずに送信対象外とする。
# 締切は秒単位で保存し、その秒の間は受付中とする（回答の保存と同じ判定）。
# 処理中（sending）の通知は、処理期限が切れたものだけを対象にする。
SKIP_CLOSED_SQL = f"""
UPDATE discord_notifications
SET status = 'failed', next_attempt_at = NULL, lease_token = NULL,
    last_error = '送信対象外のため投稿しませんでした: ' || COALESCE(
        (SELECT CASE WHEN c.status <> 'collecting' THEN '回答受付が終了しています'
                     ELSE '回答締切を過ぎています' END
         FROM scheduling_cycles AS c
         WHERE '{ID_PREFIX}' || c.id || '{ID_SUFFIX}' = discord_notifications.id),
        '調整回がありません')
WHERE id LIKE '{ID_PREFIX}%{ID_SUFFIX}'
  AND (status = 'pending' OR (status = 'sending' AND next_attempt_at <= ?1))
  AND NOT EXISTS (
      SELECT 1 FROM scheduling_cycles AS c
      WHERE '{ID_PREFIX}' || c.id || '{ID_SUFFIX}' = discord_notifications.id
        AND c.status = 'collecting' AND unixepoch(c.answer_deadline_at) >= unixepoch(?1)
  )
RETURNING id
"""


async def skip_closed_cycle_notices(db: Any, now: datetime | None = None) -> int:
    """送信処理の前に Cron から呼び出す。送信対象外にした通知の件数を返す。

    送信時点で受付中かつ締切前の回の通知だけを投稿するため、同じ実行で送信処理より先に呼ぶ。
    送信対象外の通知は failed として残る。retry_failed_notification で戻しても、次の実行で再び外す。
    """
    result = await db.prepare(SKIP_CLOSED_SQL).bind(utc_text(now or datetime.now(UTC))).all()
    return len(result["results"])
