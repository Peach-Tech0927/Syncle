"""対面活動・イベントの削除（Issue #86）のテスト。D1 の代わりにマイグレーションを適用した SQLite を使う。"""

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_registration import BACKEND, RegistrationCase
from planned_api import ACTIVITY_REGISTRATION, CYCLE_ID, EVENT_REGISTRATION

import auth
import store
from api_app import app
from services.activity_day_notifications import enqueue_day_of_activity_notifications
from services.discord_notifications import dispatch_due_notifications

PATH = "/api/organizer/activities"
# 候補日 cand_23（2027-01-23）の日本時間10時。
TEN_JST = datetime(2027, 1, 23, 1, 0, tzinfo=UTC)


class ActivityDeletionTests(RegistrationCase):
    def setUp(self):
        super().setUp()
        for migration in sorted((BACKEND / "migrations").glob("*.sql"))[1:]:
            self.db.connection.executescript(migration.read_text(encoding="utf-8"))
        # 翌日（2027-01-24）の候補日も掲載できるようにする。
        self.db.connection.execute("""INSERT INTO scheduling_candidates VALUES
            (?, 'cand_24', '2027-01-24', '2027-01-24T05:00:00Z', '2027-01-24T07:00:00Z', NULL)""", (CYCLE_ID,))
        self.db.connection.execute("INSERT INTO scheduling_candidate_results VALUES (?, 'cand_24', 4)", (CYCLE_ID,))
        self.db.connection.commit()
        self.env = SimpleNamespace(
            DB=self.db, CF_ACCESS_ISSUER="issuer", CF_ACCESS_AUD="aud", DISCORD_CHANNEL_ID="123",
        )
        self.enterContext(patch.object(auth, "_verified_email", return_value="a@example.org"))

    async def request(self, method, path, *, query=b"", authenticated=True):
        headers = [(b"content-type", b"application/json")]
        if authenticated:
            headers.append((b"cf-access-jwt-assertion", b"assertion"))
        send = AsyncMock()
        await app(
            dict(type="http", method=method, path=path, headers=headers, query_string=query, env=self.env),
            AsyncMock(return_value={"type": "http.request", "body": b""}), send,
        )
        start, response = send.call_args_list
        body = response.args[0]["body"]
        return start.args[0]["status"], json.loads(body) if body else None

    def delete(self, activity_id, **kwargs):
        return self.request("DELETE", f"{PATH}/{activity_id}", **kwargs)

    def count(self, table):
        return len(self.rows(table))

    def ids(self, table, column="id"):
        return sorted(row[column] for row in self.rows(table))

    def poll(self, notification_id):
        self.db.connection.execute(
            "INSERT INTO activity_attendance_polls (notification_id, event_date) VALUES (?, '2027-01-23')",
            (notification_id,),
        )
        self.db.connection.commit()

    def notify(self, notification_id, status):
        sent = status == "sent"
        self.db.connection.execute("""
            INSERT INTO discord_notifications
                (id, channel_id, payload_json, send_at, status, attempt_count, next_attempt_at,
                 lease_token, discord_message_id, sent_at)
            VALUES (?, '123', '{"content":"x"}', '2027-01-23T01:00:00Z', ?, 0, ?, ?, ?, ?)
        """, (
            notification_id, status,
            "2027-01-23T01:00:00Z" if status in ("pending", "sending") else None,
            "lease" if status == "sending" else None,
            f"msg-{notification_id}" if sent else None, "2027-01-23T01:00:05Z" if sent else None,
        ))
        self.db.connection.commit()

    async def test_requires_authentication_and_permission(self):
        item = await self.publish()
        self.assertEqual(await self.delete(item.root.id, authenticated=False), (401, {"error": {
            "code": "unauthenticated", "message": "運営ページでログインしてください。",
        }}))
        self.db.connection.execute("UPDATE organizers SET access_scheduling=0")
        self.db.connection.commit()
        self.assertEqual(await self.delete(item.root.id), (403, {"error": {
            "code": "forbidden", "message": "この操作を行う権限がありません。",
        }}))
        self.assertEqual(self.count("activities"), 1)

    async def test_missing_and_already_deleted_ids_return_404(self):
        not_found = (404, {"error": {"code": "not_found", "message": "指定されたデータが見つかりません。"}})
        self.assertEqual(await self.delete("act_missing"), not_found)
        item = await self.publish()
        self.assertEqual(await self.delete(item.root.id), (204, None))
        self.assertEqual(await self.delete(item.root.id), not_found)

    async def test_deletes_related_rows_and_hides_the_activity(self):
        activity = (await self.publish()).root
        event = (await self.publish(EVENT_REGISTRATION)).root
        self.assertEqual(self.count("calendar_event_syncs"), 2)

        self.assertEqual(await self.delete(activity.id), (204, None))

        self.assertEqual([row["id"] for row in self.rows("activities")], [event.id])
        self.assertEqual([row["activity_id"] for row in self.rows("activity_occurrences")], [event.id])
        self.assertEqual([row["activity_id"] for row in self.rows("activity_notification_jobs")], [event.id])
        self.assertEqual(self.count("calendar_event_syncs"), 1)
        status, body = await self.request("GET", f"/api/activities/{activity.id}")
        self.assertEqual(status, 404)
        status, body = await self.request("GET", "/api/activities", query=b"month=2027-01")
        self.assertEqual((status, [item["id"] for item in body["items"]]), (200, [event.id]))

        self.assertEqual(await self.delete(event.id), (204, None))
        for table in ("activities", "activity_occurrences", "calendar_event_syncs", "activity_notification_jobs"):
            self.assertEqual(self.count(table), 0, table)

    async def test_candidate_returns_to_unregistered_and_can_be_published_again(self):
        first = (await self.publish(key="first")).root
        await self.delete(first.id)

        status, body = await self.request(
            "GET", "/api/organizer/activity-candidates", query=b"month=2027-01",
        )
        self.assertEqual(status, 200)
        candidate = body["items"][0]
        self.assertEqual((candidate["cycle_id"], candidate["candidate_id"]), (CYCLE_ID, "cand_23"))
        self.assertEqual((candidate["registration_status"], candidate["activity_id"]), ("unregistered", None))

        second = (await self.publish()).root
        self.assertNotEqual(second.id, first.id)
        self.assertEqual(self.rows("activities")[0]["candidate_id"], ACTIVITY_REGISTRATION["candidate_id"])

    async def test_concurrent_deletes_return_204_once(self):
        activity = (await self.publish()).root
        results = await asyncio.gather(self.delete(activity.id), self.delete(activity.id))
        self.assertEqual(sorted(status for status, _ in results), [204, 404])
        self.assertEqual(self.count("activities"), 0)

    async def test_cancels_unsent_day_of_notifications_only(self):
        activity = (await self.publish()).root
        prefix = f"activity:{activity.id}:day_of:"
        self.notify(prefix + "2027-01-23", "pending")
        self.notify(prefix + "2027-01-24", "failed")
        self.notify(prefix + "2027-01-25", "sent")
        self.notify(prefix + "2027-01-26", "sending")
        # 予定 ID の先頭が同じ別の予定と、ほかの種類の通知は対象外。
        self.notify(f"activity:{activity.id}x:day_of:2027-01-23", "pending")
        self.notify(f"scheduling:{activity.id}:day_of:2027-01-23", "pending")
        for day in ("23", "25"):
            self.poll(prefix + "2027-01-" + day)

        self.assertEqual(await self.delete(activity.id), (204, None))

        self.assertEqual([row["id"] for row in self.rows("discord_notifications")], [
            prefix + "2027-01-25", prefix + "2027-01-26",
            f"activity:{activity.id}x:day_of:2027-01-23", f"scheduling:{activity.id}:day_of:2027-01-23",
        ])
        # 取り消した案内の出欠だけを削除し、送信済みの投稿の出欠は残す。
        self.assertEqual(self.ids("activity_attendance_polls", "notification_id"), [prefix + "2027-01-25"])

    async def test_cron_enqueue_before_delete_is_cancelled_with_its_poll(self):
        activity = (await self.publish()).root
        self.assertEqual(await enqueue_day_of_activity_notifications(self.env, TEN_JST), 1)
        self.assertEqual(self.count("activity_attendance_polls"), 1)

        await self.delete(activity.id)
        self.assertEqual(self.count("discord_notifications"), 0)
        self.assertEqual(self.count("activity_attendance_polls"), 0)

        self.assertEqual(await enqueue_day_of_activity_notifications(self.env, TEN_JST.replace(minute=1)), 0)
        self.assertEqual(self.count("discord_notifications"), 0)

    async def test_cron_that_read_the_list_before_delete_does_not_enqueue_after_it(self):
        activity = (await self.publish()).root
        other = (await self.publish({**ACTIVITY_REGISTRATION, "candidate_id": "cand_24"})).root
        month = await store.list_month_activities(self.env, "2027-01")
        await self.delete(activity.id)

        # 削除の前に一覧を取得していた Cron が、削除の後に予約する。予定の確認と予約は同じ文で行うため、
        # 削除済みの予定の案内は予約されず、別の Cron が送信用に取得することもない。
        with patch.object(store, "list_month_activities", AsyncMock(return_value=month)):
            self.assertEqual(await enqueue_day_of_activity_notifications(self.env, TEN_JST), 0)
        self.assertEqual(self.count("discord_notifications"), 0)
        self.assertEqual(self.count("activity_attendance_polls"), 0)
        discord = AsyncMock()
        self.assertEqual(await dispatch_due_notifications(self.db, discord, now=lambda: TEN_JST),
                         {"sent": 0, "retrying": 0, "failed": 0})
        discord.post_message.assert_not_called()

        # 一覧にある残りの予定は、翌日の同じ時刻に通常どおり予約する。
        next_day = TEN_JST.replace(day=24)
        self.assertEqual(await enqueue_day_of_activity_notifications(self.env, next_day), 1)
        self.assertEqual(self.ids("discord_notifications"), [f"activity:{other.id}:day_of:2027-01-24"])
        self.assertEqual(self.ids("activity_attendance_polls", "notification_id"),
                         [f"activity:{other.id}:day_of:2027-01-24"])

    def test_openapi(self):
        op = app.openapi()["paths"][f"{PATH}/{{activity_id}}"]["delete"]
        self.assertEqual(op["operationId"], "delete_activity")
        self.assertEqual(op["security"], [{"CloudflareAccess": []}])
        self.assertEqual(set(op["responses"]), {"204", "401", "403", "404"})
        self.assertNotIn("content", op["responses"]["204"])
        for code in ("401", "403", "404"):
            media = op["responses"][code]["content"]["application/json"]
            self.assertEqual(media["schema"]["$ref"], "#/components/schemas/ApiError")
        parameter, = op["parameters"]
        self.assertEqual((parameter["in"], parameter["name"]), ("path", "activity_id"))
