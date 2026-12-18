"""Cron Triggers から呼び出す定期処理。"""

from typing import Any

from discord_client import DiscordClient
from services.activity_day_notifications import enqueue_day_of_activity_notifications
from services.discord_notifications import dispatch_due_notifications


async def run_scheduled(env: Any) -> None:
    token = getattr(env, "DISCORD_BOT_TOKEN", None)
    if not isinstance(token, str) or not token:
        # トークン未設定の環境（ローカルや CI）では送信せず、予約を残す。
        print("discord: DISCORD_BOT_TOKEN が未設定のため送信を省略しました")
        return
    try:
        # 同じ実行の中で投稿できるよう、送信より先に予約する。
        created = await enqueue_day_of_activity_notifications(env)
        if created:
            print(f"discord: 当日案内を {created} 件予約しました")
    except Exception as exc:  # noqa: BLE001 - 予約に失敗しても予約済みの通知は送信する
        print(f"discord: 当日案内を予約できませんでした: {exc}")
    counts = await dispatch_due_notifications(env.DB, DiscordClient(token))
    if any(counts.values()):
        print(f"discord: {counts}")
