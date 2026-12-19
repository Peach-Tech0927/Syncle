"""掲載から定期処理、活動詳細までをローカル SQLite と Google の応答例で検証する。"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from test_registration import RegistrationCase, TIMED, UNTIMED

import google_calendar_client as google
from planned_api import EVENT_REGISTRATION
from scheduled import run_scheduled
from services import calendar_sync
from services.discord_notifications import utc_text
from store import get_activity


class CalendarSyncTests(RegistrationCase):
    def setUp(self):
        super().setUp()
        self.env = SimpleNamespace(DB=self.db, GOOGLE_CALENDAR_ID="shared@example.org", APP_ORIGIN="https://app.test/",
                                   GOOGLE_SERVICE_ACCOUNT_JSON="secret")
        self.events = {}
        self.enterContext(patch.object(google, "_assertion", return_value="signed"))
        self.request = self.enterContext(patch.object(google, "_request", side_effect=self.google_response))

    async def google_response(self, url, **options):
        if url == google.TOKEN_URL:
            return 200, {"access_token": "access"}
        self.assertEqual(options["headers"]["Authorization"], "Bearer access")
        self.assertTrue(url.startswith(google.CALENDARS_URL + "/shared%40example.org/events"))
        if options.get("method") == "POST":
            event = json.loads(options["body"])
            self.assertNotIn(event["id"], self.events)
            event["htmlLink"] = "https://calendar.google.com/calendar/event?eid=" + event["id"]
            self.events[event["id"]] = event
            return 200, event
        event = self.events.get(url.rsplit("/", 1)[-1])
        return (200, event) if event else (404, {})

    async def dispatch(self):
        await calendar_sync.dispatch_calendar_events(self.env)

    def make_due(self):
        self.db.connection.execute("""
            UPDATE calendar_event_syncs SET next_attempt_at = '2000-01-01T00:00:00Z' WHERE status = 'pending'
        """)

    async def test_mixed_days_and_first_link_without_discord(self):
        days = [UNTIMED, TIMED, {**UNTIMED, "date": "2028-02-29"}, {**UNTIMED, "date": "2027-12-31"}]
        activity = (await self.publish({**EVENT_REGISTRATION, "occurrences": days})).root
        self.request.assert_not_called()
        await run_scheduled(self.env, datetime(2027, 1, 1, tzinfo=UTC))
        self.assertEqual(len(self.events), 4)
        self.assertEqual(self.request.await_count, 5)  # 4件の送信でトークンは1回だけ取得。
        by_date = {event["description"].split("?date=")[1]: event for event in self.events.values()}
        first = by_date[TIMED["date"]]
        self.assertEqual(first["summary"], activity.title)
        self.assertEqual(first["location"], "市民交流センター")
        self.assertEqual(first["description"], f"https://app.test/activities/{activity.id}?date=2027-01-24")
        self.assertEqual(first["start"], {"dateTime": TIMED["starts_at"], "timeZone": "Asia/Tokyo"})
        self.assertEqual(first["end"], {"dateTime": TIMED["ends_at"], "timeZone": "Asia/Tokyo"})
        for start, end in [("2027-02-01", "2027-02-02"), ("2028-02-29", "2028-03-01"), ("2027-12-31", "2028-01-01")]:
            self.assertEqual(by_date[start]["start"], {"date": start})
            self.assertEqual(by_date[start]["end"], {"date": end})
        detail = await get_activity(self.env, activity.id)
        self.assertEqual(detail["google_calendar"], {"status": "registered", "event_url": first["htmlLink"]})
        await self.dispatch()
        self.assertEqual(self.request.await_count, 5)

    async def test_unconfigured_and_opted_out(self):
        activity = (await self.publish({**EVENT_REGISTRATION, "register_google_calendar": False})).root
        self.assertIsNone((await get_activity(self.env, activity.id))["google_calendar"])
        await self.dispatch()
        await self.publish()
        with patch.object(self.env, "GOOGLE_SERVICE_ACCOUNT_JSON", ""):
            await self.dispatch()
        self.assertEqual(self.rows("calendar_event_syncs")[0]["attempt_count"], 0)
        self.db.connection.execute("UPDATE calendar_event_syncs SET next_attempt_at = NULL")
        await self.dispatch()  # 連携導入前の予約は自動で送らない。
        self.request.assert_not_called()

    async def test_concurrent_runs_and_classroom(self):
        await self.publish()
        await asyncio.gather(self.dispatch(), self.dispatch())
        event, = self.events.values()
        self.assertEqual(event["location"], "9号館405号室")
        self.assertEqual(self.rows("calendar_event_syncs")[0]["attempt_count"], 1)

    async def test_timeout_after_insert_then_lookup_without_another_insert(self):
        await self.publish()

        async def timeout(url, **options):
            result = await self.google_response(url, **options)
            if url != google.TOKEN_URL:
                raise google.CalendarError("通信エラー", retryable=True)
            return result

        self.request.side_effect = timeout
        await self.dispatch()
        row, = self.rows("calendar_event_syncs")
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["last_error"], "通信エラー")
        self.assertGreater(row["next_attempt_at"], utc_text(datetime.now(UTC)))
        self.request.side_effect = self.google_response
        await self.dispatch()
        self.assertEqual(self.request.await_count, 2)
        self.make_due()
        await self.dispatch()
        row, = self.rows("calendar_event_syncs")
        self.assertEqual(row["status"], "registered")
        self.assertIsNone(row["last_error"])
        self.assertTrue(self.request.await_args.args[0].endswith("/" + row["google_event_id"]))
        self.assertEqual(len(self.events), 1)

    async def test_failed_day_does_not_block_other_days_and_notifies_organizers_only(self):
        self.env.GOOGLE_CALENDAR_ALERT_CHANNEL_ID = "operators"
        self.env.DISCORD_CHANNEL_ID = "public"
        activity = (await self.publish({**EVENT_REGISTRATION, "occurrences": [TIMED, UNTIMED]})).root

        async def partial(url, **options):
            if url != google.TOKEN_URL and "date" in json.loads(options["body"])["start"]:
                return 403, {"error": {"message": "private data"}}
            return await self.google_response(url, **options)

        self.request.side_effect = partial
        await self.dispatch()
        detail = await get_activity(self.env, activity.id)
        self.assertEqual(detail["google_calendar"], {"status": "failed", "event_url": None})
        self.assertEqual({r["status"] for r in self.rows("calendar_event_syncs")}, {"failed", "registered"})
        await self.dispatch()
        alert, = self.rows("discord_notifications")
        self.assertEqual(alert["channel_id"], "operators")
        self.assertIn("403", alert["payload_json"])
        self.assertNotIn("private data", alert["payload_json"])

    async def test_retry_rate_limits_and_wait_until_due(self):
        await self.publish()
        for count, status in enumerate([429, 403, 500, 503, 408, 502], start=1):
            self.make_due()
            error = {"error": {"errors": [{"reason": "rateLimitExceeded"}]}}
            responses = [(200, {"access_token": "access"})]
            if count > 1:
                responses.append((404, {}))
            self.request.side_effect = [*responses, (status, error)]
            start = datetime.now(UTC)
            await self.dispatch()
            row, = self.rows("calendar_event_syncs")
            self.assertEqual(row["attempt_count"], count)
            if count < calendar_sync.MAX_ATTEMPTS:
                self.assertEqual(row["status"], "pending")
                self.assertGreaterEqual(row["next_attempt_at"], utc_text(start + timedelta(minutes=2 ** (count - 1))))
            else:
                self.assertEqual(row["status"], "failed")
                self.assertIsNone(row["next_attempt_at"])

    async def test_expired_claim_cannot_overwrite_newer_success(self):
        await self.publish()
        now = datetime.now(UTC)
        old = await calendar_sync._claim(self.db, now)
        self.assertIsNone(await calendar_sync._claim(self.db, now))
        self.make_due()
        await self.dispatch()
        await calendar_sync._record_error(self.env, old, google.CalendarError("古い結果"), now)
        row, = self.rows("calendar_event_syncs")
        self.assertEqual((row["status"], row["attempt_count"]), ("registered", 2))
