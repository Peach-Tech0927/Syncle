"""Cron Triggers から呼び出す定期処理。"""

from datetime import datetime
from typing import Any

from discord_client import DiscordClient
from services.discord_notifications import dispatch_due_notifications
from services.scheduling_aggregation import aggregate_due_cycles


async def run_scheduled(env: Any, scheduled_at: datetime) -> None:
    # 毎分の Cron のうち、毎時05分のイベントで集計する。遅延時もイベントの予定時刻で判定する。
    if scheduled_at.minute == 5:
        try:
            await aggregate_due_cycles(env.DB, scheduled_at)
        except Exception as exc:
            print(f"scheduling: 調整回の取得に失敗しました: {exc}")

    token = getattr(env, "DISCORD_BOT_TOKEN", None)
    if not isinstance(token, str) or not token:
        # トークン未設定の環境（ローカルや CI）では送信せず、予約を残す。
        print("discord: DISCORD_BOT_TOKEN が未設定のため送信を省略しました")
        return
    counts = await dispatch_due_notifications(env.DB, DiscordClient(token))
    if any(counts.values()):
        print(f"discord: {counts}")
