import asyncio
import json
import sqlite3
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from discord_client import Posted, Rejected, Retryable, classify, message_body
from scheduled import run_scheduled
from services.discord_notifications import (
    LEASE, MAX_ATTEMPTS, discord_nonce, dispatch_due_notifications, enqueue_notification,
    retry_failed_notification,
)

BACKEND = Path(__file__).resolve().parents[1]
START = datetime(2027, 1, 10, 0, 0, tzinfo=UTC)


class Statement:
    def __init__(self, connection, sql, params=()):
        self.connection = connection
        self.sql = sql
        self.params = params

    def bind(self, *params):
        return Statement(self.connection, self.sql, params)

    async def first(self):
        # D1 と同様に、文ごとに確定させる。
        await asyncio.sleep(0)
        with self.connection:
            row = self.connection.execute(self.sql, self.params).fetchone()
        return SimpleNamespace(**dict(row)) if row else None

    async def run(self):
        await asyncio.sleep(0)
        with self.connection:
            self.connection.execute(self.sql, self.params)


class Database:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        for migration in sorted((BACKEND / "migrations").glob("*.sql")):
            self.connection.executescript(migration.read_text())

    def prepare(self, sql):
        return Statement(self.connection, sql)


class FakeDiscord:
    """nonce が同じ再送には既存のメッセージを返す、Discord の enforce_nonce を模したもの。"""

    def __init__(self, results=()):
        self.results = list(results)
        self.calls = []
        self.messages = {}

    async def __call__(self, channel_id, payload, nonce):
        self.calls.append((channel_id, payload, nonce))
        await asyncio.sleep(0)
        if self.results:
            result = self.results.pop(0)
            if isinstance(result, Exception):
                raise result
            if result != "post":
                return result
        message_id = self.messages.setdefault(nonce, str(1000 + len(self.messages)))
        return Posted(message_id)


class Clock:
    def __init__(self, value=START):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, **kwargs):
        self.value += timedelta(**kwargs)


class DiscordNotificationCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Database()
        self.addCleanup(self.db.connection.close)
        self.clock = Clock()

    def row(self, notification_id="activity:act_1:published"):
        row = self.db.connection.execute(
            "SELECT * FROM discord_notifications WHERE id = ?", (notification_id,)
        ).fetchone()
        return dict(row)

    async def enqueue(self, notification_id="activity:act_1:published", send_at=START):
        return await enqueue_notification(
            self.db, notification_id, "123456789", {"content": "1月の活動が決まりました"}, send_at,
        )

    def dispatch(self, discord):
        return dispatch_due_notifications(self.db, discord, self.clock)

    async def test_enqueue_saves_pending_notification_once(self):
        self.assertTrue(await self.enqueue())
        self.assertFalse(await self.enqueue(send_at=START + timedelta(days=1)))

        row = self.row()
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["send_at"], "2027-01-10T00:00:00Z")
        self.assertEqual(row["next_attempt_at"], "2027-01-10T00:00:00Z")
        self.assertEqual(json.loads(row["payload_json"]), {"content": "1月の活動が決まりました"})

    async def test_enqueue_requires_identifier_channel_and_payload(self):
        with self.assertRaises(ValueError):
            await enqueue_notification(self.db, "", "123", {"content": "x"}, START)
        with self.assertRaises(ValueError):
            await enqueue_notification(self.db, "id", "", {"content": "x"}, START)

    async def test_posts_only_after_send_time_and_saves_message_id(self):
        await self.enqueue(send_at=START + timedelta(minutes=5))
        discord = FakeDiscord()

        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 0, "failed": 0})
        self.assertEqual(discord.calls, [])

        self.clock.advance(minutes=5)
        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 0, "failed": 0})
        self.assertEqual(discord.calls, [
            ("123456789", {"content": "1月の活動が決まりました"}, discord_nonce("activity:act_1:published")),
        ])
        row = self.row()
        self.assertEqual(row["status"], "sent")
        self.assertEqual(row["discord_message_id"], "1000")
        self.assertEqual(row["sent_at"], "2027-01-10T00:05:00Z")
        self.assertEqual(row["attempt_count"], 1)
        self.assertIsNone(row["lease_token"])

        self.clock.advance(minutes=10)
        await self.dispatch(discord)
        self.assertEqual(len(discord.calls), 1)

    async def test_overlapping_cron_runs_post_each_notification_once(self):
        for index in range(5):
            await self.enqueue(f"scheduling:{index}")
        discord = FakeDiscord()

        results = await asyncio.gather(*(self.dispatch(discord) for _ in range(3)))

        self.assertEqual(sum(result["sent"] for result in results), 5)
        self.assertEqual(len(discord.calls), 5)
        self.assertEqual(len({nonce for _, _, nonce in discord.calls}), 5)

    async def test_timeout_is_retried_with_same_nonce_without_duplicate_post(self):
        await self.enqueue()
        # 1回目は Discord 側で投稿されたが、応答を受け取る前にタイムアウトした。
        discord = FakeDiscord()
        discord.messages[discord_nonce("activity:act_1:published")] = "999"
        discord.results = [Retryable("Discord API がタイムアウトしました")]

        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 1, "failed": 0})
        row = self.row()
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["next_attempt_at"], "2027-01-10T00:01:00Z")
        self.assertEqual(row["last_error"], "Discord API がタイムアウトしました")

        await self.dispatch(discord)
        self.assertEqual(len(discord.calls), 1)  # 再試行時刻の前は送らない

        self.clock.advance(minutes=1)
        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 0, "failed": 0})
        self.assertEqual(discord.calls[0][2], discord.calls[1][2])
        self.assertEqual(self.row()["discord_message_id"], "999")
        self.assertEqual(self.row()["attempt_count"], 2)

    async def test_interrupted_send_is_reclaimed_after_lease_expires(self):
        await self.enqueue()
        self.db.connection.execute("""
            UPDATE discord_notifications
            SET status = 'sending', lease_token = 'crashed', attempt_count = 1, next_attempt_at = ?
        """, ((START + LEASE).strftime("%Y-%m-%dT%H:%M:%SZ"),))
        self.db.connection.commit()
        discord = FakeDiscord()

        await self.dispatch(discord)
        self.assertEqual(discord.calls, [])

        self.clock.advance(minutes=2)
        await self.dispatch(discord)
        self.assertEqual(self.row()["status"], "sent")
        self.assertEqual(self.row()["attempt_count"], 2)

    async def test_late_result_from_expired_lease_does_not_overwrite(self):
        await self.enqueue()
        clock = self.clock

        async def slow_then_reclaimed(channel_id, payload, nonce):
            # 送信中にリースが切れ、別の実行が投稿を済ませた。
            clock.advance(minutes=3)
            await dispatch_due_notifications(self.db, FakeDiscord(), clock)
            return Retryable("タイムアウト")

        await dispatch_due_notifications(self.db, slow_then_reclaimed, clock)
        self.assertEqual(self.row()["status"], "sent")

    async def test_rejected_notification_fails_and_can_be_retried(self):
        await self.enqueue()
        discord = FakeDiscord([Rejected("HTTP 403: Missing Access")])

        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 0, "failed": 1})
        row = self.row()
        self.assertEqual((row["status"], row["last_error"]), ("failed", "HTTP 403: Missing Access"))
        self.assertIsNone(row["next_attempt_at"])

        self.clock.advance(hours=1)
        await self.dispatch(discord)
        self.assertEqual(len(discord.calls), 1)

        self.assertTrue(await retry_failed_notification(self.db, "activity:act_1:published", self.clock()))
        self.assertFalse(await retry_failed_notification(self.db, "activity:act_1:published", self.clock()))
        await self.dispatch(discord)
        self.assertEqual(self.row()["status"], "sent")

    async def test_gives_up_after_max_attempts_with_backoff(self):
        await self.enqueue()
        discord = FakeDiscord([Retryable("HTTP 503")] * MAX_ATTEMPTS)
        delays = []

        for _ in range(MAX_ATTEMPTS):
            await self.dispatch(discord)
            row = self.row()
            if row["status"] == "pending":
                due = datetime.fromisoformat(row["next_attempt_at"])
                delays.append(int((due - self.clock()).total_seconds() // 60))
                self.clock.value = due

        self.assertEqual(delays, [1, 2, 4, 8, 16])
        self.assertEqual(self.row()["status"], "failed")
        self.assertEqual(self.row()["attempt_count"], MAX_ATTEMPTS)

    async def test_rate_limit_waits_and_stops_the_run(self):
        await self.enqueue("a")
        await self.enqueue("b")
        discord = FakeDiscord([Retryable("HTTP 429", retry_after=2.5)])

        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 1, "failed": 0})
        self.assertEqual(len(discord.calls), 1)
        self.assertEqual(self.row("a")["next_attempt_at"], "2027-01-10T00:00:02Z")

    async def test_sender_exception_is_retried_and_other_notifications_continue(self):
        await self.enqueue("a")
        await self.enqueue("b")
        discord = FakeDiscord([RuntimeError("boom")])

        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 1, "failed": 0})
        self.assertEqual(self.row("a")["status"], "pending")
        self.assertIn("boom", self.row("a")["last_error"])
        self.assertEqual(self.row("b")["status"], "sent")

    async def test_scheduled_run_skips_without_token(self):
        await self.enqueue()
        await run_scheduled(SimpleNamespace(DB=self.db, DISCORD_BOT_TOKEN=None))
        self.assertEqual(self.row()["status"], "pending")


class ClassifyTest(unittest.TestCase):
    def test_success_returns_message_id(self):
        self.assertEqual(classify(200, '{"id": "42"}'), Posted("42"))

    def test_success_without_id_is_retried(self):
        self.assertIsInstance(classify(200, "not json"), Retryable)

    def test_rate_limit_uses_retry_after(self):
        result = classify(429, '{"message": "You are being rate limited.", "retry_after": 1.5}')
        self.assertEqual(result, Retryable("HTTP 429: You are being rate limited.", 1.5))

    def test_server_errors_are_retried(self):
        self.assertIsInstance(classify(502, "<html>bad gateway</html>"), Retryable)

    def test_client_errors_are_rejected(self):
        self.assertEqual(classify(403, '{"message": "Missing Access", "code": 50001}'),
                         Rejected("HTTP 403: Missing Access"))

    def test_message_body_enforces_nonce_and_disables_mentions(self):
        self.assertEqual(message_body({"content": "@everyone"}, "abc"), {
            "allowed_mentions": {"parse": []}, "content": "@everyone",
            "nonce": "abc", "enforce_nonce": True,
        })

    def test_nonce_fits_discord_limit_and_is_stable(self):
        nonce = discord_nonce("activity:" + "x" * 100)
        self.assertEqual(len(nonce), 25)
        self.assertEqual(nonce, discord_nonce("activity:" + "x" * 100))
