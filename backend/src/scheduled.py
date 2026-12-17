"""Cron Triggers から呼び出す定期処理。"""

from typing import Any

from discord_client import DiscordClient
from services.discord_notifications import dispatch_due_notifications


def _setting(env: Any, name: str) -> str:
    value = getattr(env, name, None)
    return value if isinstance(value, str) else ""


async def run_scheduled(env: Any) -> None:
    token = _setting(env, "DISCORD_BOT_TOKEN")
    if not token:
        # トークン未設定の環境（ローカルや CI）では送信せず、予約を残す。
        print("discord: DISCORD_BOT_TOKEN が未設定のため送信を省略しました")
        return
    counts = await dispatch_due_notifications(env.DB, DiscordClient(token).post_message)
    if any(counts.values()):
        print(f"discord: {counts}")
