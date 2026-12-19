"""対面活動・イベントの削除（Issue #86）のテスト。D1 の代わりにマイグレーションを適用した SQLite を使う。"""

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

PATH = "/api/organizer/activities"
# 候補日 cand_23（2027-01-23）の日本時間10時。
TEN_JST = datetime(2027, 1, 23, 1, 0, tzinfo=UTC)


class ActivityDeletionTests(RegistrationCase):
    def setUp(self):
        super().setUp()
        self.db.connection.executescript((BACKEND / "migrations/0002_discord_notifications.sql").read_text())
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
        candidate, = body["items"]
        self.assertEqual((candidate["cycle_id"], candidate["candidate_id"]), (CYCLE_ID, "cand_23"))
        self.assertEqual((candidate["registration_status"], candidate["activity_id"]), ("unregistered", None))

        second = (await self.publish()).root
        self.assertNotEqual(second.id, first.id)
        self.assertEqual(self.rows("activities")[0]["candidate_id"], ACTIVITY_REGISTRATION["candidate_id"])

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

        self.assertEqual(await self.delete(activity.id), (204, None))

        self.assertEqual([row["id"] for row in self.rows("discord_notifications")], [
            prefix + "2027-01-25", prefix + "2027-01-26",
            f"activity:{activity.id}x:day_of:2027-01-23", f"scheduling:{activity.id}:day_of:2027-01-23",
        ])

    async def test_cron_does_not_enqueue_a_deleted_activity(self):
        activity = (await self.publish()).root
        self.assertEqual(await enqueue_day_of_activity_notifications(self.env, TEN_JST), 1)
        await self.delete(activity.id)
        self.assertEqual(self.count("discord_notifications"), 0)

        self.assertEqual(await enqueue_day_of_activity_notifications(self.env, TEN_JST.replace(minute=1)), 0)
        self.assertEqual(self.count("discord_notifications"), 0)

    async def test_cron_cancels_a_notice_for_an_activity_deleted_after_it_was_read(self):
        activity = (await self.publish()).root
        month = await store.list_month_activities(self.env, "2027-01")
        await self.delete(activity.id)

        # 削除の前に一覧を取得していた Cron が、削除の後に予約した場合。
        other = (await self.publish(EVENT_REGISTRATION)).root
        self.notify(f"activity:{other.id}:day_of:2027-01-23", "pending")
        with patch.object(store, "list_month_activities", AsyncMock(return_value=month)):
            await enqueue_day_of_activity_notifications(self.env, TEN_JST)
        # 削除された予定の予約だけを取り消し、残っている予定の予約は残す。
        self.assertEqual([row["id"] for row in self.rows("discord_notifications")],
                         [f"activity:{other.id}:day_of:2027-01-23"])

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
