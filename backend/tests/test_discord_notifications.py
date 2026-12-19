import asyncio
import json
import sqlite3
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from discord_client import (
    DiscordClient,
    NotFound, Posted, Rejected, Retryable, classify, match_page, message_body, snowflake, tagged,
)
from scheduled import run_scheduled
from services.discord_notifications import (
    LEASE, MAX_ATTEMPTS, discord_nonce, notification_ref, dispatch_due_notifications, enqueue_notification,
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
    """Discord を模したもの。enforce_nonce による重複防止は NONCE_WINDOW の間だけ効く。"""

    NONCE_WINDOW = timedelta(minutes=5)

    def __init__(self, clock, results=(), lookups=(), link_preview=False):
        self.clock = clock
        self.link_preview = link_preview
        self.results = list(results)
        self.lookups = list(lookups)
        self.calls = []
        self.finds = []
        self.messages = []  # (id, nonce, created_at, 履歴で返すメッセージ)

    def accept(self, payload, nonce):
        now = self.clock()
        for message_id, other, created, _ in self.messages:
            if other == nonce and now - created < self.NONCE_WINDOW:
                return message_id
        message_id = str(1000 + len(self.messages))
        embeds = list(payload.get("embeds", []))
        if self.link_preview:
            # Discord が本文の URL からリンクプレビューの埋め込みを追加する。
            embeds.append({"type": "link", "title": "Preview", "url": "https://example.org"})
        history = {"id": message_id, "author": {"id": "bot"}, "content": payload["content"], "embeds": embeds}
        self.messages.append((message_id, nonce, now, history))
        return message_id

    async def post_message(self, channel_id, payload, nonce):
        self.calls.append((channel_id, payload, nonce))
        await asyncio.sleep(0)
        result = self.results.pop(0) if self.results else "post"
        if isinstance(result, Exception):
            raise result
        if result == "post":
            return Posted(self.accept(payload, nonce))
        if result == "accepted_then_timeout":
            # Discord は投稿を受理したが、応答を受け取る前にタイムアウトした。
            self.accept(payload, nonce)
            return Retryable("Discord API がタイムアウトしました", uncertain=True)
        return result

    async def find_message(self, channel_id, ref, since):
        self.finds.append(since)
        if self.lookups:
            return self.lookups.pop(0)
        history = [message for _, _, created, message in self.messages if created >= since]
        message_id = match_page(history, ref, "bot")
        return Posted(message_id) if message_id else NotFound()

    @property
    def posted(self):
        return [message_id for message_id, *_ in self.messages]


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
        self.env = SimpleNamespace(DB=self.db, DISCORD_CHANNEL_ID="123456789")

    def row(self, notification_id="activity:act_1:published"):
        row = self.db.connection.execute(
            "SELECT * FROM discord_notifications WHERE id = ?", (notification_id,)
        ).fetchone()
        return dict(row)

    async def enqueue(self, notification_id="activity:act_1:published", send_at=START, **kwargs):
        return await enqueue_notification(
            self.env, notification_id, {"content": "1月の活動が決まりました"}, send_at, **kwargs,
        )

    def discord(self, results=(), lookups=(), link_preview=False):
        return FakeDiscord(self.clock, results, lookups, link_preview)

    def dispatch(self, discord):
        return dispatch_due_notifications(self.db, discord, self.clock)

    def due_in_minutes(self, notification_id="activity:act_1:published"):
        due = datetime.fromisoformat(self.row(notification_id)["next_attempt_at"])
        return int((due - self.clock()).total_seconds() // 60)

    async def test_enqueue_saves_pending_notification_once(self):
        self.assertTrue(await self.enqueue())
        self.assertFalse(await self.enqueue(send_at=START + timedelta(days=1)))

        row = self.row()
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["channel_id"], "123456789")
        self.assertEqual(row["send_at"], "2027-01-10T00:00:00Z")
        self.assertEqual(row["next_attempt_at"], "2027-01-10T00:00:00Z")
        self.assertEqual(json.loads(row["payload_json"]), {"content": "1月の活動が決まりました"})

    async def test_enqueue_uses_configured_channel_unless_given(self):
        await self.enqueue("default")
        await self.enqueue("other", channel_id="555")
        self.env.DISCORD_CHANNEL_ID = "777"
        discord = self.discord()

        await self.dispatch(discord)

        self.assertEqual(sorted(call[0] for call in discord.calls), ["123456789", "555"])

    async def test_enqueue_requires_identifier_channel_and_payload(self):
        with self.assertRaises(ValueError):
            await enqueue_notification(self.env, "", {"content": "x"}, START)
        with self.assertRaises(ValueError):
            await enqueue_notification(self.env, "id", {}, START)
        with self.assertRaises(ValueError):
            await enqueue_notification(SimpleNamespace(DB=self.db), "id", {"content": "x"}, START)

    async def test_posts_only_after_send_time_and_saves_message_id(self):
        await self.enqueue(send_at=START + timedelta(minutes=5))
        discord = self.discord()

        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 0, "failed": 0})
        self.assertEqual(discord.calls, [])

        self.clock.advance(minutes=5)
        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 0, "failed": 0})
        self.assertEqual(discord.calls, [
            ("123456789", {"content": "1月の活動が決まりました\n-# 通知 " + notification_ref("activity:act_1:published")},
             discord_nonce("activity:act_1:published")),
        ])
        self.assertEqual(discord.finds, [])  # 結果が確定している送信では照合しない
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
        discord = self.discord()

        results = await asyncio.gather(*(self.dispatch(discord) for _ in range(3)))

        self.assertEqual(sum(result["sent"] for result in results), 5)
        self.assertEqual(len(discord.calls), 5)
        self.assertEqual(len(discord.posted), 5)

    async def test_timeout_within_nonce_window_is_not_posted_twice(self):
        await self.enqueue()
        discord = self.discord(["accepted_then_timeout"])

        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 1, "failed": 0})
        row = self.row()
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["uncertain_since"], "2027-01-10T00:00:00Z")
        self.assertEqual(self.due_in_minutes(), 1)

        await self.dispatch(discord)
        self.assertEqual(len(discord.calls), 1)  # 再試行時刻の前は送らない

        self.clock.advance(minutes=1)
        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 0, "failed": 0})
        self.assertEqual(discord.posted, ["1000"])
        self.assertEqual(self.row()["discord_message_id"], "1000")
        self.assertEqual(len(discord.calls), 1)  # 照合で見つかったので投稿しない

    async def test_timeout_after_nonce_window_is_not_posted_twice(self):
        await self.enqueue()
        discord = self.discord(["accepted_then_timeout"])
        await self.dispatch(discord)

        # 次の Cron が nonce の有効期間（5分）を過ぎてから動いた。
        self.clock.advance(minutes=6)
        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 0, "failed": 0})

        self.assertEqual(discord.posted, ["1000"])
        self.assertEqual(len(discord.calls), 1)
        self.assertEqual(discord.finds, [START - timedelta(minutes=1)])
        self.assertEqual(self.row()["discord_message_id"], "1000")

    async def test_link_preview_does_not_cause_duplicate_post(self):
        payload = {"content": "詳細 https://example.org", "embeds": [{"title": "1月の活動"}]}
        await enqueue_notification(self.env, "with-link", payload, START)
        discord = self.discord(["accepted_then_timeout"], link_preview=True)
        await self.dispatch(discord)

        self.clock.advance(minutes=6)
        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 0, "failed": 0})

        self.assertEqual(discord.posted, ["1000"])
        self.assertEqual(len(discord.calls), 1)
        self.assertEqual(self.row("with-link")["discord_message_id"], "1000")

    async def test_same_content_of_other_notification_is_not_matched(self):
        await self.enqueue("a")
        discord = self.discord()
        await self.dispatch(discord)

        # 30秒後に同じ本文の別通知 B を送ったが、受理される前にタイムアウトした。
        self.clock.advance(seconds=30)
        await self.enqueue("b", send_at=self.clock())
        discord.results = [Retryable("タイムアウト", uncertain=True)]
        await self.dispatch(discord)

        self.clock.advance(minutes=6)
        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 0, "failed": 0})

        self.assertEqual(discord.posted, ["1000", "1001"])
        self.assertEqual(self.row("a")["discord_message_id"], "1000")
        self.assertEqual(self.row("b")["discord_message_id"], "1001")
        self.assertEqual(self.row("b")["status"], "sent")

    async def test_save_failure_does_not_leave_notification_sending(self):
        await self.enqueue("a")
        await self.enqueue("b")
        # 別の通知がすでに同じメッセージ ID を持っている状態を作る。
        self.db.connection.execute("""
            UPDATE discord_notifications
            SET status = 'sent', discord_message_id = '1000', sent_at = next_attempt_at,
                next_attempt_at = NULL
            WHERE id = 'b'
        """)
        self.db.connection.commit()

        self.assertEqual(await self.dispatch(self.discord()), {"sent": 0, "retrying": 1, "failed": 0})

        row = self.row("a")
        self.assertEqual(row["status"], "pending")
        self.assertIn("送信結果を保存できませんでした", row["last_error"])
        self.assertEqual(row["uncertain_since"], "2027-01-10T00:00:00Z")

    async def test_enqueue_rejects_content_too_long_with_identifier(self):
        with self.assertRaises(ValueError):
            await enqueue_notification(self.env, "long", {"content": "x" * 1990}, START)

    async def test_unposted_timeout_is_posted_again_after_lookup(self):
        await self.enqueue()
        discord = self.discord([Retryable("タイムアウト", uncertain=True)])
        await self.dispatch(discord)

        self.clock.advance(minutes=6)
        await self.dispatch(discord)

        self.assertEqual(len(discord.finds), 1)
        self.assertEqual(len(discord.calls), 2)
        self.assertEqual(discord.calls[0][2], discord.calls[1][2])
        self.assertEqual(discord.posted, ["1000"])
        self.assertEqual(self.row()["status"], "sent")

    async def test_failed_lookup_does_not_post(self):
        await self.enqueue()
        discord = self.discord(
            ["accepted_then_timeout"], lookups=[Retryable("HTTP 503: unavailable")],
        )
        await self.dispatch(discord)

        self.clock.advance(minutes=6)
        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 1, "failed": 0})
        self.assertEqual(len(discord.calls), 1)
        self.assertEqual(self.row()["last_error"], "HTTP 503: unavailable")

        self.clock.advance(minutes=2)
        await self.dispatch(discord)
        self.assertEqual(discord.posted, ["1000"])
        self.assertEqual(self.row()["discord_message_id"], "1000")

    async def test_interrupted_send_is_reclaimed_and_checked_after_lease_expires(self):
        await self.enqueue()
        self.db.connection.execute("""
            UPDATE discord_notifications
            SET status = 'sending', lease_token = 'crashed', attempt_count = 1, next_attempt_at = ?
        """, ((START + LEASE).strftime("%Y-%m-%dT%H:%M:%SZ"),))
        self.db.connection.commit()
        discord = self.discord()

        await self.dispatch(discord)
        self.assertEqual(discord.calls, [])

        self.clock.advance(minutes=2)
        await self.dispatch(discord)
        self.assertEqual(discord.finds, [START - timedelta(minutes=1)])
        self.assertEqual(self.row()["status"], "sent")
        self.assertEqual(self.row()["attempt_count"], 2)

    async def test_late_result_from_expired_lease_does_not_overwrite(self):
        await self.enqueue()
        clock = self.clock
        other = self.discord()
        test = self

        class Slow(FakeDiscord):
            async def post_message(self, channel_id, payload, nonce):
                # 送信中にリースが切れ、別の実行が投稿を済ませた。
                clock.advance(minutes=3)
                await dispatch_due_notifications(test.db, other, clock)
                return Retryable("タイムアウト", uncertain=True)

        await dispatch_due_notifications(self.db, Slow(clock), clock)
        self.assertEqual(self.row()["status"], "sent")
        self.assertEqual(self.row()["discord_message_id"], "1000")

    async def test_rejected_notification_fails_and_can_be_retried(self):
        await self.enqueue()
        discord = self.discord([Rejected("HTTP 403: Missing Access")])

        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 0, "failed": 1})
        row = self.row()
        self.assertEqual((row["status"], row["last_error"]), ("failed", "HTTP 403: Missing Access"))
        self.assertIsNone(row["next_attempt_at"])
        self.assertIsNone(row["uncertain_since"])

        self.clock.advance(hours=1)
        await self.dispatch(discord)
        self.assertEqual(len(discord.calls), 1)

        self.assertTrue(await retry_failed_notification(self.db, "activity:act_1:published", self.clock()))
        self.assertFalse(await retry_failed_notification(self.db, "activity:act_1:published", self.clock()))
        await self.dispatch(discord)
        self.assertEqual(self.row()["status"], "sent")

    async def test_gives_up_after_max_attempts_with_backoff(self):
        await self.enqueue()
        discord = self.discord([Retryable("HTTP 503", uncertain=True)] * MAX_ATTEMPTS)
        delays = []

        for _ in range(MAX_ATTEMPTS):
            await self.dispatch(discord)
            if self.row()["status"] == "pending":
                delays.append(self.due_in_minutes())
                self.clock.advance(minutes=delays[-1])

        self.assertEqual(delays, [1, 2, 4, 8, 16])
        self.assertEqual(self.row()["status"], "failed")
        self.assertEqual(self.row()["attempt_count"], MAX_ATTEMPTS)
        self.assertEqual(self.row()["uncertain_since"], "2027-01-10T00:00:00Z")

    async def test_rate_limit_waits_and_stops_the_run(self):
        await self.enqueue("a")
        await self.enqueue("b")
        discord = self.discord([Retryable("HTTP 429", retry_after=2.5)])

        self.assertEqual(await self.dispatch(discord), {"sent": 0, "retrying": 1, "failed": 0})
        self.assertEqual(len(discord.calls), 1)
        self.assertEqual(self.row("a")["next_attempt_at"], "2027-01-10T00:00:02Z")
        self.assertIsNone(self.row("a")["uncertain_since"])

    async def test_sender_exception_is_retried_and_other_notifications_continue(self):
        await self.enqueue("a")
        await self.enqueue("b")
        discord = self.discord([RuntimeError("boom")])

        self.assertEqual(await self.dispatch(discord), {"sent": 1, "retrying": 1, "failed": 0})
        self.assertEqual(self.row("a")["status"], "pending")
        self.assertIn("boom", self.row("a")["last_error"])
        self.assertEqual(self.row("b")["status"], "sent")

    async def test_scheduled_run_skips_without_token(self):
        await self.enqueue()
        await run_scheduled(SimpleNamespace(DB=self.db, DISCORD_BOT_TOKEN=None), START)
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

    def test_server_errors_are_uncertain(self):
        self.assertTrue(classify(504, "").uncertain)
        self.assertFalse(classify(429, '{"retry_after": 1}').uncertain)

    def test_snowflake_matches_discord_epoch(self):
        self.assertEqual(snowflake(datetime(2015, 1, 1, tzinfo=UTC)), 0)
        self.assertEqual(snowflake(datetime(2015, 1, 1, 0, 0, 1, tzinfo=UTC)), 1000 << 22)

    def test_tagged_appends_identifier_line(self):
        self.assertEqual(tagged({"content": "通知", "embeds": []}, "abc"),
                         {"content": "通知\n-# 通知 abc", "embeds": []})
        self.assertEqual(tagged({"embeds": [{"title": "t"}]}, "abc"),
                         {"embeds": [{"title": "t"}], "content": "-# 通知 abc"})

    def test_match_page_requires_bot_author_and_identifier(self):
        page = [
            {"id": "1", "author": {"id": "user"}, "content": "通知\n-# 通知 abc"},
            {"id": "2", "author": {"id": "bot"}, "content": "通知\n-# 通知 xyz"},
            {"id": "3", "author": {"id": "bot"}, "content": "通知\n-# 通知 abc",
             "embeds": [{"type": "link", "url": "https://example.org"}]},
        ]
        self.assertEqual(match_page(page, "abc", "bot"), "3")
        self.assertIsNone(match_page(page[:2], "abc", "bot"))

    def test_nonce_fits_discord_limit_and_is_stable(self):
        nonce = discord_nonce("activity:" + "x" * 100)
        self.assertEqual(len(nonce), 25)
        self.assertEqual(nonce, discord_nonce("activity:" + "x" * 100))


class DiscordClientFindTest(unittest.IsolatedAsyncioTestCase):
    def client(self, responses):
        client = DiscordClient("token")
        requests = []

        async def request(method, path, body=None):
            requests.append(path)
            status, data = responses.pop(0)
            return status, json.dumps(data)

        client._request = request
        return client, requests

    async def test_finds_message_on_later_page(self):
        first = [{"id": str(i), "author": {"id": "bot"}, "content": "他"} for i in range(1, 101)]
        client, requests = self.client([
            (200, {"id": "bot"}),
            (200, first),
            (200, [{"id": "200", "author": {"id": "bot"}, "content": "通知\n-# 通知 ref"}]),
        ])

        result = await client.find_message("ch", "ref", datetime(2015, 1, 1, 0, 0, 1, tzinfo=UTC))

        self.assertEqual(result, Posted("200"))
        self.assertEqual(requests, [
            "/users/@me",
            f"/channels/ch/messages?after={1000 << 22}&limit=100",
            "/channels/ch/messages?after=100&limit=100",
        ])

    async def test_not_found_and_failures(self):
        client, _ = self.client([(200, {"id": "bot"}), (200, [])])
        self.assertEqual(await client.find_message("ch", "ref", START), NotFound())

        client, _ = self.client([(200, {"id": "bot"}), (503, {"message": "down"})])
        result = await client.find_message("ch", "ref", START)
        self.assertEqual(result, Retryable("HTTP 503: down"))

        client, _ = self.client([(200, {"id": "bot"}), (403, {"message": "Missing Access"})])
        self.assertEqual(await client.find_message("ch", "ref", START),
                         Rejected("HTTP 403: Missing Access"))
