"""Cron Triggers から呼び出す定期処理。"""

from datetime import UTC, datetime
from typing import Any

from discord_client import DiscordClient
from services.activity_attendance import add_pending_reactions, is_tally_time, tally_attendance
from services.activity_day_notifications import enqueue_day_of_activity_notifications, register_posted_polls
from services.calendar_sync import dispatch_calendar_events
from services.discord_notifications import dispatch_due_notifications
from services.scheduling import open_next_month
from services.scheduling_aggregation import aggregate_due_cycles
from services.scheduling_open_notifications import skip_closed_cycle_notices


async def run_scheduled(env: Any, scheduled_at: datetime) -> None:
    try:
        await open_next_month(env.DB, scheduled_at, getattr(env, "SCHEDULING_EXCLUDED_DATES", ""))
    except Exception as exc:
        print(f"scheduling: 翌月の自動受付に失敗しました: {exc}")

    # 毎分の Cron のうち、毎時05分のイベントで集計する。遅延時もイベントの予定時刻で判定する。
    if scheduled_at.minute == 5:
        try:
            await aggregate_due_cycles(env.DB, scheduled_at)
        except Exception as exc:
            print(f"scheduling: 調整回の取得に失敗しました: {exc}")

    try:
        await dispatch_calendar_events(env)
    except Exception:
        # 認証情報を含む可能性があるため例外の本文は記録しない。
        print("calendar: 共有カレンダーの登録処理に失敗しました")

    token = getattr(env, "DISCORD_BOT_TOKEN", None)
    if not isinstance(token, str) or not token:
        # トークン未設定の環境（ローカルや CI）では送信せず、予約を残す。
        print("discord: DISCORD_BOT_TOKEN が未設定のため送信を省略しました")
        return
    try:
        # 受付開始の通知は、送信時点で受付中かつ締切前の回だけ投稿する。送信処理より先に対象外を外す。
        skipped = await skip_closed_cycle_notices(env.DB)
        if skipped:
            print(f"discord: 受付が終了した回の通知 {skipped} 件を送信対象外にしました")
    except Exception as exc:  # noqa: BLE001
        # 対象外の通知を投稿しないよう、この回の送信を見送って次の実行で再び確かめる。
        print(f"discord: 受付開始の通知を確認できなかったため送信を見送りました: {exc}")
        return
    try:
        # 同じ実行の中で投稿できるよう、送信より先に予約する。
        created = await enqueue_day_of_activity_notifications(env)
        if created:
            print(f"discord: 当日案内を {created} 件予約しました")
    except Exception as exc:  # noqa: BLE001 - 予約に失敗しても予約済みの通知は送信する
        print(f"discord: 当日案内を予約できませんでした: {exc}")
    client = DiscordClient(token)
    counts = await dispatch_due_notifications(env.DB, client)
    if any(counts.values()):
        print(f"discord: {counts}")
    try:
        # 同じ実行で投稿した当日案内にも、続けてリアクションを付ける。
        current = datetime.now(UTC)
        await register_posted_polls(env.DB, current)
        await add_pending_reactions(env.DB, client, current)
    except Exception as exc:  # noqa: BLE001 - 付与できなくても集計は続ける
        print(f"discord: 出欠のリアクションを付けられませんでした: {exc}")
    if is_tally_time(scheduled_at):
        try:
            await tally_attendance(env.DB, client, scheduled_at)
        except Exception as exc:  # noqa: BLE001
            print(f"discord: 出欠を集計できませんでした: {exc}")
