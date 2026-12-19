"""対面活動の当日案内の出欠リアクション（Issue #54）のテスト。D1 の代わりにマイグレーションを適用した SQLite を使う。"""

import asyncio
import json
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

import scheduled
from discord_client import MAX_CONTENT_LENGTH, DiscordClient, Done, Posted, Rejected, Retryable
from services.activity_attendance import (
    ABSENT, ATTENDING, ELLIPSIS, GUIDE, add_pending_reactions, count_reactions, edited_content, shorten_title, tallied_content,
    tally_attendance,
)
from services.activity_day_notifications import (
    enqueue_day_of_activity_notifications, notification_id, register_posted_polls,
)
from services.discord_notifications import dispatch_due_notifications, notification_ref
from test_activity_day_notifications import TEN_JST, Database

KEY = notification_id("act_a", "2027-02-20")


class FakeDiscord:
    """投稿・リアクション・編集を覚えておく Discord の代わり。Bot のユーザー ID は "bot"。"""

    def __init__(self, reaction_results=()):
        self.messages = {}
        self.posts = []
        self.reaction_calls = []
        self.reaction_results = list(reaction_results)
        self.edits = []
        self.gets = 0

    async def post_message(self, channel_id, payload, nonce):
        message_id = str(1000 + len(self.messages))
        self.posts.append((channel_id, payload))
        self.messages[message_id] = {"content": payload["content"], "reactions": {}}
        return Posted(message_id)

    async def find_message(self, channel_id, ref, since):
        raise AssertionError("照合は呼ばれない想定")

    def react(self, message_id, user, emoji):
        self.messages[message_id]["reactions"].setdefault(emoji, set()).add(user)

    def unreact(self, message_id, user, emoji):
        self.messages[message_id]["reactions"][emoji].discard(user)

    async def add_reaction(self, channel_id, message_id, emoji):
        self.reaction_calls.append((message_id, emoji))
        result = self.reaction_results.pop(0) if self.reaction_results else Done()
        if isinstance(result, Done):
            self.react(message_id, "bot", emoji)
        return result

    async def get_message(self, channel_id, message_id):
        self.gets += 1
        reactions = [
            {"emoji": {"id": None, "name": emoji}, "count": len(users), "me": "bot" in users}
            for emoji, users in self.messages[message_id]["reactions"].items() if users
        ]
        return Done({"id": message_id, "content": self.messages[message_id]["content"], "reactions": reactions})

    async def edit_message(self, channel_id, message_id, content):
        self.edits.append(content)
        self.messages[message_id]["content"] = content
        return Done({"id": message_id})


class AttendanceTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Database()
        self.addCleanup(self.db.connection.close)
        self.env = SimpleNamespace(DB=self.db, DISCORD_CHANNEL_ID="123456789")
        self.db.add("act_a")

    def poll(self):
        return dict(self.db.connection.execute(
            "SELECT * FROM activity_attendance_polls WHERE notification_id = ?", (KEY,)
        ).fetchone())

    async def post(self, discord, now=TEN_JST):
        await enqueue_day_of_activity_notifications(self.env, now)
        await dispatch_due_notifications(self.db, discord, now=lambda: now)

    async def test_adds_both_reactions_to_posted_notice(self):
        discord = FakeDiscord()
        await self.post(discord)

        self.assertEqual(await add_pending_reactions(self.db, discord, TEN_JST), 1)
        self.assertEqual(discord.reaction_calls, [("1000", ATTENDING), ("1000", ABSENT)])
        self.assertEqual(self.poll()["reactions_added_at"], "2027-02-20T01:00:00Z")

        # 付与済みの案内には再び付けない。
        self.assertEqual(await add_pending_reactions(self.db, discord, TEN_JST + timedelta(minutes=5)), 0)
        self.assertEqual(len(discord.reaction_calls), 2)

    async def test_does_not_react_before_notice_is_posted(self):
        await enqueue_day_of_activity_notifications(self.env, TEN_JST)
        discord = FakeDiscord()
        self.assertEqual(await add_pending_reactions(self.db, discord, TEN_JST), 0)
        self.assertEqual(discord.reaction_calls, [])

    async def test_reaction_failure_is_retried_on_original_message_without_reposting(self):
        discord = FakeDiscord(reaction_results=[Done(), Retryable("HTTP 503: down")])
        await self.post(discord)

        self.assertEqual(await add_pending_reactions(self.db, discord, TEN_JST), 0)
        poll = self.poll()
        self.assertIsNone(poll["reactions_added_at"])
        self.assertEqual(poll["reaction_next_attempt_at"], "2027-02-20T01:01:00Z")
        self.assertEqual(poll["last_error"], "HTTP 503: down")

        # 次の実行では投稿し直さず、同じメッセージに付け直す。
        later = TEN_JST + timedelta(minutes=1)
        await self.post(discord, later)
        self.assertEqual(await add_pending_reactions(self.db, discord, later), 1)
        self.assertEqual(len(discord.posts), 1)
        self.assertEqual(discord.reaction_calls[2:], [("1000", ATTENDING), ("1000", ABSENT)])
        self.assertIsNone(self.poll()["last_error"])

    async def test_rejected_reaction_is_retried_after_permission_is_fixed(self):
        # 「リアクションの追加」権限がなく 403 になっても、権限を直した後の実行で同じ投稿に付ける。
        discord = FakeDiscord(reaction_results=[Rejected("HTTP 403: Missing Permissions")] * 5)
        await self.post(discord)
        now = TEN_JST
        for expected_delay in (1, 2, 4, 8, 15):
            self.assertEqual(await add_pending_reactions(self.db, discord, now), 0)
            poll = self.poll()
            self.assertEqual(poll["last_error"], "HTTP 403: Missing Permissions")
            now += timedelta(minutes=expected_delay)
            self.assertEqual(poll["reaction_next_attempt_at"], now.strftime("%Y-%m-%dT%H:%M:%SZ"))

        # 権限が直り、付与に成功する。
        self.assertEqual(await add_pending_reactions(self.db, discord, now), 1)
        self.assertEqual(discord.reaction_calls[-2:], [("1000", ATTENDING), ("1000", ABSENT)])
        self.assertEqual(len(discord.posts), 1)
        poll = self.poll()
        self.assertIsNotNone(poll["reactions_added_at"])
        self.assertIsNone(poll["last_error"])

    async def test_long_failing_notice_does_not_block_others(self):
        # 403 が続いて試行回数が増えても、待ち時間は15分のままで、後続の案内にも付ける。
        self.db.add("act_b")
        discord = FakeDiscord(reaction_results=[Rejected("HTTP 403: Missing Permissions")])
        await self.post(discord)
        with self.db.connection:
            self.db.connection.execute(
                "UPDATE activity_attendance_polls SET reaction_attempt_count = 41 WHERE notification_id = ?", (KEY,))

        self.assertEqual(await add_pending_reactions(self.db, discord, TEN_JST), 1)
        poll = self.poll()
        self.assertEqual((poll["reaction_attempt_count"], poll["reaction_next_attempt_at"]),
                         (42, "2027-02-20T01:15:00Z"))
        other = notification_id("act_b", "2027-02-20")
        added = self.db.connection.execute(
            "SELECT reactions_added_at FROM activity_attendance_polls WHERE notification_id = ?", (other,)
        ).fetchone()[0]
        self.assertIsNotNone(added)

    async def test_no_reactions_after_event_day(self):
        discord = FakeDiscord(reaction_results=[Retryable("HTTP 503: down")])
        await self.post(discord)
        await add_pending_reactions(self.db, discord, TEN_JST)
        next_day = datetime(2027, 2, 20, 15, 0, tzinfo=UTC)  # 2027-02-21 0:00 JST
        self.assertEqual(await add_pending_reactions(self.db, discord, next_day), 0)
        self.assertEqual(len(discord.reaction_calls), 1)

    async def test_tally_excludes_bot_and_counts_both_choices(self):
        discord = FakeDiscord()
        await self.post(discord)
        await add_pending_reactions(self.db, discord, TEN_JST)
        discord.react("1000", "alice", ATTENDING)
        discord.react("1000", "bob", ATTENDING)
        discord.react("1000", "bob", ABSENT)  # 両方を押した人はそれぞれ1件

        self.assertEqual(await tally_attendance(self.db, discord, TEN_JST + timedelta(minutes=5)), 1)

        ref = notification_ref(KEY)
        content = discord.messages["1000"]["content"]
        self.assertEqual(content.splitlines()[-2:], ["出欠: 参加 2件 / 不参加 1件", f"-# 通知 {ref}"])
        self.assertIn("会場: 9号館 405号室", content)
        poll = self.poll()
        self.assertEqual((poll["attending_count"], poll["absent_count"]), (2, 1))

    async def test_tally_reflects_removal_and_skips_edit_when_unchanged(self):
        discord = FakeDiscord()
        await self.post(discord)
        await add_pending_reactions(self.db, discord, TEN_JST)
        discord.react("1000", "alice", ATTENDING)
        await tally_attendance(self.db, discord, TEN_JST + timedelta(minutes=5))
        await tally_attendance(self.db, discord, TEN_JST + timedelta(minutes=10))
        self.assertEqual(len(discord.edits), 1)

        discord.unreact("1000", "alice", ATTENDING)
        await tally_attendance(self.db, discord, TEN_JST + timedelta(minutes=15))
        self.assertEqual(len(discord.edits), 2)
        self.assertIn("出欠: 参加 0件 / 不参加 0件", discord.edits[-1])

    async def test_tally_only_on_event_day(self):
        discord = FakeDiscord()
        await self.post(discord)
        next_day = datetime(2027, 2, 20, 15, 0, tzinfo=UTC)
        self.assertEqual(await tally_attendance(self.db, discord, next_day), 0)
        self.assertEqual(discord.gets, 0)
        last = datetime(2027, 2, 20, 14, 55, tzinfo=UTC)  # 2027-02-20 23:55 JST
        self.assertEqual(await tally_attendance(self.db, discord, last), 1)

    async def test_tally_failure_keeps_previous_counts(self):
        discord = FakeDiscord()
        await self.post(discord)

        async def fail(*args):
            return Retryable("HTTP 503: down")

        discord.get_message = fail
        self.assertEqual(await tally_attendance(self.db, discord, TEN_JST), 0)
        poll = self.poll()
        self.assertIsNone(poll["attending_count"])
        self.assertEqual(poll["last_error"], "HTTP 503: down")

    async def legacy_post(self, discord):
        """出欠の機能を入れる前の版で、10時に当日案内を投稿した状態にする（出欠の登録はない）。"""
        await self.post(discord)
        with self.db.connection:
            self.db.connection.execute("DELETE FROM activity_attendance_polls")
            for key, payload_json in self.db.connection.execute(
                    "SELECT id, payload_json FROM discord_notifications").fetchall():
                payload = json.loads(payload_json)
                # 旧版は案内文を付けず、活動名も省略しない。
                payload["content"] = payload["content"].replace(f"\n{GUIDE}", "")
                title = self.db.connection.execute(
                    "SELECT title FROM activities WHERE id = ?", (key.split(":")[1],)).fetchone()
                if title:
                    payload["content"] = "\n".join(
                        f"活動名: {title[0]}" if line.startswith("活動名: ") else line
                        for line in payload["content"].split("\n"))
                self.db.connection.execute(
                    "UPDATE discord_notifications SET payload_json = ? WHERE id = ?", (json.dumps(payload), key))

    async def test_notice_posted_before_rollout_is_registered_and_tallied(self):
        discord = FakeDiscord()
        await self.legacy_post(discord)
        later = TEN_JST + timedelta(hours=1, minutes=5)  # 11:05 JST に導入

        await register_posted_polls(self.db, later)
        self.assertEqual(await add_pending_reactions(self.db, discord, later), 1)
        self.assertEqual(discord.reaction_calls, [("1000", ATTENDING), ("1000", ABSENT)])
        discord.react("1000", "alice", ATTENDING)
        self.assertEqual(await tally_attendance(self.db, discord, later), 1)
        lines = discord.messages["1000"]["content"].splitlines()
        self.assertEqual(lines[-3:-1], [GUIDE, "出欠: 参加 1件 / 不参加 0件"])
        self.assertEqual(len(discord.posts), 1)

        # 登録済みの案内は変えない。
        await register_posted_polls(self.db, later + timedelta(minutes=1))
        self.assertIsNotNone(self.poll()["reactions_added_at"])

    async def test_long_notice_posted_before_rollout_keeps_time_and_venue(self):
        # 旧版で、活動名「あ」1,919文字・識別子を含めて1,990文字の案内を投稿していた状態にする。
        self.db.add("act_a2", title="あ" * 1919)
        key = notification_id("act_a2", "2027-02-20")
        discord = FakeDiscord()
        await self.legacy_post(discord)
        legacy = json.loads(self.db.connection.execute(
            "SELECT payload_json FROM discord_notifications WHERE id = ?", (key,)).fetchone()[0])["content"]
        ref = notification_ref(key)
        self.assertEqual(len(f"{legacy}\n-# 通知 {ref}"), 1990)
        message_id = self.db.connection.execute(
            "SELECT discord_message_id FROM discord_notifications WHERE id = ?", (key,)).fetchone()[0]

        later = TEN_JST + timedelta(hours=1, minutes=5)
        await register_posted_polls(self.db, later)
        await add_pending_reactions(self.db, discord, later)
        discord.react(message_id, "alice", ATTENDING)
        self.assertEqual(await tally_attendance(self.db, discord, later), 2)

        edited = discord.messages[message_id]["content"]
        self.assertLessEqual(len(edited), MAX_CONTENT_LENGTH)
        lines = edited.splitlines()
        self.assertTrue(lines[1].startswith("活動名: あ") and lines[1].endswith(ELLIPSIS))
        self.assertEqual(lines[2:], [
            "時刻: 17:00〜20:00", "会場: 9号館 405号室", GUIDE, "出欠: 参加 1件 / 不参加 0件", f"-# 通知 {ref}",
        ])

    async def test_register_posted_polls_only_for_today(self):
        discord = FakeDiscord()
        await self.legacy_post(discord)
        next_day = datetime(2027, 2, 20, 15, 0, tzinfo=UTC)
        await register_posted_polls(self.db, next_day)
        count = self.db.connection.execute("SELECT COUNT(*) FROM activity_attendance_polls").fetchone()[0]
        self.assertEqual(count, 0)

    async def test_scheduled_run_reacts_after_posting_and_tallies_every_five_minutes(self):
        discord = FakeDiscord()
        env = SimpleNamespace(DB=self.db, DISCORD_CHANNEL_ID="123456789", DISCORD_BOT_TOKEN="token")
        clock = {"now": TEN_JST}

        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock["now"]

        with mock.patch.object(scheduled, "DiscordClient", lambda token: discord), \
                mock.patch.object(scheduled, "datetime", FrozenDatetime), \
                mock.patch("services.discord_notifications.datetime", FrozenDatetime), \
                mock.patch("services.activity_day_notifications.datetime", FrozenDatetime):
            await scheduled.run_scheduled(env, TEN_JST)
            self.assertEqual(len(discord.posts), 1)
            self.assertEqual(discord.reaction_calls, [("1000", ATTENDING), ("1000", ABSENT)])
            self.assertEqual(len(discord.edits), 1)  # 10:00 の集計で 0件 を表示する

            discord.react("1000", "alice", ATTENDING)
            for minute in (1, 2, 3, 4):
                clock["now"] = TEN_JST.replace(minute=minute)
                await scheduled.run_scheduled(env, clock["now"])
            self.assertEqual(len(discord.edits), 1)

            clock["now"] = TEN_JST.replace(minute=5)
            await scheduled.run_scheduled(env, clock["now"])
            self.assertIn("出欠: 参加 1件 / 不参加 0件", discord.edits[-1])
            self.assertEqual(len(discord.posts), 1)


class CountReactionsTest(unittest.TestCase):
    def test_counts_unicode_reactions_without_bot(self):
        message = {"reactions": [
            {"emoji": {"id": None, "name": ATTENDING}, "count": 4, "me": True},
            {"emoji": {"id": None, "name": ABSENT}, "count": 1, "me": False},
            {"emoji": {"id": None, "name": "👍"}, "count": 9, "me": False},
            {"emoji": {"id": "123", "name": ATTENDING}, "count": 5, "me": False},  # 同名のカスタム絵文字
        ]}
        self.assertEqual(count_reactions(message), (3, 1))

    def test_missing_reactions_are_zero(self):
        self.assertEqual(count_reactions({}), (0, 0))
        self.assertEqual(count_reactions({"reactions": [
            {"emoji": {"id": None, "name": ATTENDING}, "count": 1, "me": True},
        ]}), (0, 0))

    def test_edited_content_keeps_short_notice_and_adds_guide_once(self):
        self.assertEqual(edited_content("本文", "ref", 1, 2), tallied_content(f"本文\n{GUIDE}", "ref", 1, 2))
        self.assertEqual(edited_content(f"本文\n{GUIDE}", "ref", 1, 2), tallied_content(f"本文\n{GUIDE}", "ref", 1, 2))

    def test_tallied_content_keeps_identifier_last(self):
        self.assertEqual(tallied_content("案内", "abc", 1, 2), "案内\n出欠: 参加 1件 / 不参加 2件\n-# 通知 abc")

    def test_enqueue_shortens_long_title_and_keeps_time_and_venue(self):
        db = Database()
        self.addCleanup(db.connection.close)
        # 旧版では識別子を含めて1,990文字で予約できた活動名。
        db.add("act_long", title="あ" * 1919)
        env = SimpleNamespace(DB=db, DISCORD_CHANNEL_ID="1")
        self.assertEqual(asyncio.run(enqueue_day_of_activity_notifications(env, TEN_JST)), 1)
        key = notification_id("act_long", "2027-02-20")
        content = json.loads(db.connection.execute(
            "SELECT payload_json FROM discord_notifications WHERE id = ?", (key,)).fetchone()[0])["content"]
        lines = content.splitlines()
        self.assertTrue(lines[1].startswith("活動名: あ") and lines[1].endswith(ELLIPSIS))
        self.assertEqual(lines[2:], ["時刻: 17:00〜20:00", "会場: 9号館 405号室", GUIDE])
        # 件数がどれだけ増えても上限に収まる。
        tallied = tallied_content(content, notification_ref(key), 99999, 99999)
        self.assertEqual(len(tallied), MAX_CONTENT_LENGTH)
        self.assertEqual(db.connection.execute("SELECT COUNT(*) FROM activity_attendance_polls").fetchone()[0], 1)

    def test_shorten_title_requires_title_line(self):
        with self.assertRaises(ValueError):
            shorten_title("時刻: 未定", 1)
        with self.assertRaises(ValueError):
            shorten_title("活動名: あ", 5)


class DiscordClientActionTest(unittest.IsolatedAsyncioTestCase):
    def client(self, responses):
        client = DiscordClient("token")
        requests = []

        async def request(method, path, body=None):
            requests.append((method, path, body))
            status, data = responses.pop(0)
            return status, json.dumps(data) if data is not None else ""

        client._request = request
        return client, requests

    async def test_add_reaction_encodes_emoji(self):
        client, requests = self.client([(204, None)])
        self.assertEqual(await client.add_reaction("ch", "42", ATTENDING), Done(None))
        self.assertEqual(requests, [("PUT", "/channels/ch/messages/42/reactions/%E2%9C%85/@me", None)])

    async def test_get_and_edit_message(self):
        client, requests = self.client([(200, {"id": "42", "reactions": []}), (200, {"id": "42"})])
        self.assertEqual(await client.get_message("ch", "42"), Done({"id": "42", "reactions": []}))
        self.assertIsInstance(await client.edit_message("ch", "42", "本文"), Done)
        self.assertEqual(requests[1], (
            "PATCH", "/channels/ch/messages/42", {"content": "本文", "allowed_mentions": {"parse": []}},
        ))

    async def test_failures_are_classified(self):
        client, _ = self.client([(503, {"message": "down"}), (404, {"message": "Unknown Message"}),
                                 (429, {"message": "slow", "retry_after": 2})])
        self.assertEqual(await client.add_reaction("ch", "42", ABSENT), Retryable("HTTP 503: down"))
        self.assertEqual(await client.get_message("ch", "42"), Rejected("HTTP 404: Unknown Message"))
        self.assertEqual(await client.edit_message("ch", "42", "x"), Retryable("HTTP 429: slow", 2.0))
