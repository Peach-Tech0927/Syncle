"""Cron Triggers から呼び出す定期処理。"""

from typing import Any

from discord_client import DiscordClient
from services.discord_notifications import dispatch_due_notifications


async def run_scheduled(env: Any) -> None:
    token = getattr(env, "DISCORD_BOT_TOKEN", None)
    if not isinstance(token, str) or not token:
        # トークン未設定の環境（ローカルや CI）では送信せず、予約を残す。
        print("discord: DISCORD_BOT_TOKEN が未設定のため送信を省略しました")
        return
    counts = await dispatch_due_notifications(env.DB, DiscordClient(token))
    if any(counts.values()):
        print(f"discord: {counts}")
