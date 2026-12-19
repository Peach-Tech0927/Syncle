"""対面活動の当日案内（Issue #53）のテスト。D1 の代わりにマイグレーションを適用した SQLite を使う。"""

import json
import sqlite3
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from discord_client import Posted
from services.activity_day_notifications import (
    enqueue_day_of_activity_notifications, message_payload, notification_id,
)
from services.discord_notifications import dispatch_due_notifications

BACKEND = Path(__file__).resolve().parents[1]
# 2027-02-20 10:00 JST
TEN_JST = datetime(2027, 2, 20, 1, 0, tzinfo=UTC)


class Statement:
    def __init__(self, connection, sql, params=()):
        self.connection, self.sql, self.params = connection, sql, params

    def bind(self, *params):
        return Statement(self.connection, self.sql, params)

    async def first(self):
        with self.connection:
            row = self.connection.execute(self.sql, self.params).fetchone()
        return SimpleNamespace(**dict(row)) if row else None

    async def run(self):
        with self.connection:
            self.connection.execute(self.sql, self.params)

    async def all(self):
        rows = self.connection.execute(self.sql, self.params).fetchall()
        return {"results": [dict(row) for row in rows]}


class Database:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        for migration in sorted((BACKEND / "migrations").glob("*.sql")):
            self.connection.executescript(migration.read_text(encoding="utf-8"))

    def prepare(self, sql):
        return Statement(self.connection, sql)

    def add(self, activity_id, kind="activity", status="confirmed", location='{"venue":"9","room":"405"}',
            occurrences=(("2027-02-20", "2027-02-20T08:00:00Z", "2027-02-20T11:00:00Z"),), title="対面活動"):
        with self.connection:
            self.connection.execute(
                "INSERT INTO activities (id, kind, title, status, location_json) VALUES (?, ?, ?, ?, ?)",
                (activity_id, kind, title, status, location),
            )
            for index, (local_date, starts_at, ends_at) in enumerate(occurrences):
                self.connection.execute(
                    "INSERT INTO activity_occurrences (id, activity_id, local_date, starts_at, ends_at)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (f"{activity_id}_{index}", activity_id, local_date, starts_at, ends_at),
                )


class FakeDiscord:
    def __init__(self):
        self.calls = []

    async def post_message(self, channel_id, payload, nonce):
        self.calls.append((channel_id, payload))
        return Posted(str(1000 + len(self.calls)))

    async def find_message(self, channel_id, ref, since):
        raise AssertionError("照合は呼ばれない想定")


class DayOfActivityNotificationTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Database()
        self.addCleanup(self.db.connection.close)
        self.env = SimpleNamespace(DB=self.db, DISCORD_CHANNEL_ID="123456789")

    def rows(self):
        return [dict(row) for row in self.db.connection.execute(
            "SELECT * FROM discord_notifications ORDER BY id"
        )]

    async def test_enqueues_one_notification_per_todays_confirmed_activity(self):
        self.db.add("act_a")
        self.db.add("act_b", title="夜の対面活動", location='{"venue":"3","room":"101"}',
                    occurrences=[("2027-02-20", "2027-02-20T10:00:00Z", None)])
        self.db.add("act_other_day", occurrences=[("2027-02-21", "2027-02-21T08:00:00Z", None)])

        self.assertEqual(await enqueue_day_of_activity_notifications(self.env, TEN_JST), 2)

        rows = self.rows()
        self.assertEqual([row["id"] for row in rows], [
            "activity:act_a:day_of:2027-02-20", "activity:act_b:day_of:2027-02-20",
        ])
        self.assertTrue(all(row["send_at"] == "2027-02-20T01:00:00Z" for row in rows))
        self.assertTrue(all(row["channel_id"] == "123456789" for row in rows))
        self.assertEqual(json.loads(rows[0]["payload_json"])["content"], (
            "**本日の対面活動のお知らせ**\n活動名: 対面活動\n時刻: 17:00〜20:00\n会場: 9号館 405号室\n"
            "✅ 参加 / ❌ 不参加 のリアクションで出欠を教えてください"
        ))
        self.assertIn("時刻: 19:00〜\n会場: 3号館 101号室", json.loads(rows[1]["payload_json"])["content"])

    async def test_skips_events_and_unconfirmed_activities(self):
        self.db.add("evt", kind="event", location='{"type":"external_venue","venue":"市民交流センター"}')
        self.db.add("act_done", status="completed")

        self.assertEqual(await enqueue_day_of_activity_notifications(self.env, TEN_JST), 0)
        self.assertEqual(self.rows(), [])

    async def test_does_nothing_outside_the_ten_oclock_window(self):
        self.db.add("act_a")
        for now in (datetime(2027, 2, 20, 0, 59, tzinfo=UTC), datetime(2027, 2, 20, 2, 0, tzinfo=UTC)):
            self.assertEqual(await enqueue_day_of_activity_notifications(self.env, now), 0)
        self.assertEqual(self.rows(), [])

    async def test_repeated_runs_enqueue_once_and_post_once(self):
        self.db.add("act_a")
        discord = FakeDiscord()
        for minute in range(3):
            now = TEN_JST.replace(minute=minute)
            await enqueue_day_of_activity_notifications(self.env, now)
            await dispatch_due_notifications(self.db, discord, now=lambda now=now: now)

        self.assertEqual(len(discord.calls), 1)
        channel_id, payload = discord.calls[0]
        self.assertEqual(channel_id, "123456789")
        self.assertIn("活動名: 対面活動", payload["content"])
        self.assertEqual(self.rows()[0]["status"], "sent")

    async def test_late_run_within_window_still_enqueues_for_ten_oclock(self):
        self.db.add("act_a")
        late = TEN_JST.replace(minute=30)
        self.assertEqual(await enqueue_day_of_activity_notifications(self.env, late), 1)
        self.assertEqual(self.rows()[0]["send_at"], "2027-02-20T01:00:00Z")

    async def test_multi_day_activity_uses_todays_occurrence(self):
        self.db.add("act_multi", occurrences=[
            ("2027-02-19", "2027-02-19T08:00:00Z", "2027-02-19T09:00:00Z"),
            ("2027-02-20", "2027-02-20T05:00:00Z", "2027-02-20T06:00:00Z"),
        ])
        await enqueue_day_of_activity_notifications(self.env, TEN_JST)
        self.assertIn("時刻: 14:00〜15:00", json.loads(self.rows()[0]["payload_json"])["content"])


class MessagePayloadTest(unittest.TestCase):
    def test_unknown_time_and_venue(self):
        payload = message_payload(
            {"title": "対面活動", "location": None},
            {"date": "2027-02-20", "starts_at": None, "ends_at": None},
        )
        self.assertEqual(payload["content"], (
            "**本日の対面活動のお知らせ**\n活動名: 対面活動\n時刻: 未定\n会場: 未定\n"
            "✅ 参加 / ❌ 不参加 のリアクションで出欠を教えてください"
        ))

    def test_notification_id(self):
        self.assertEqual(notification_id("act_a", "2027-02-20"), "activity:act_a:day_of:2027-02-20")
