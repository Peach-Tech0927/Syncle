import asyncio
import json
import sqlite3
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pydantic import ValidationError

BACKEND = Path(__file__).resolve().parents[1]

from planned_api import ACTIVITY_REGISTRATION, CYCLE_ID, EVENT_REGISTRATION
from schemas import ActivityDetail, RegisterActivity
from services.registration import RegistrationError, register_activity


class Statement:
    def __init__(self, connection, sql, params=()):
        self.connection = connection
        self.sql = sql
        self.params = params

    def bind(self, *params):
        return Statement(self.connection, self.sql, params)

    def execute(self):
        return self.connection.execute(self.sql, self.params)

    async def first(self):
        row = self.execute().fetchone()
        return SimpleNamespace(**row) if row else None

    async def all(self):
        return {"results": [dict(row) for row in self.execute()]}

    async def run(self):
        self.execute()


class Database:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        for migration in sorted((BACKEND / "migrations").glob("*.sql")):
            self.connection.executescript(migration.read_text())

    def prepare(self, sql):
        return Statement(self.connection, sql)

    async def batch(self, statements):
        # Let competing callers finish their reads before either transaction commits.
        await asyncio.sleep(0)
        with self.connection:
            return [
                SimpleNamespace(results=[SimpleNamespace(**row) for row in statement.execute().fetchall()])
                for statement in statements
            ]


UNTIMED = {"date": "2027-02-01", "starts_at": None, "ends_at": None}
TIMED = EVENT_REGISTRATION["occurrences"][0]


class RegistrationCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Database()
        db = self.db.connection
        self.addCleanup(db.close)
        db.execute("INSERT INTO organizers VALUES ('a','a@example.org',1),('b','b@example.org',1)")
        db.execute("""INSERT INTO scheduling_cycles VALUES
                      (?, '2027-01', 'January', 'aggregated', '2026-12-19T00:00:00Z',
                       '2026-12-20T00:00:00Z')""", (CYCLE_ID,))
        db.execute("""INSERT INTO scheduling_candidates VALUES
                      (?, 'cand_23', '2027-01-23', '2027-01-23T05:00:00Z',
                       '2027-01-23T07:00:00Z', NULL)""", (CYCLE_ID,))
        db.execute("INSERT INTO scheduling_candidate_results VALUES (?, 'cand_23', 5)", (CYCLE_ID,))
        db.commit()

    def publish(self, data=ACTIVITY_REGISTRATION, key=None, organizer="a"):
        return register_activity(self.db, organizer, RegisterActivity.model_validate(data), key)

    def rows(self, table):
        return [dict(row) for row in self.db.connection.execute(f"SELECT * FROM {table}")]

    async def check_error(self, request, status, code, activity_id=None):
        with self.assertRaises(RegistrationError) as caught:
            await request
        self.assertEqual(caught.exception.status_code, status)
        error = caught.exception.body.error
        self.assertEqual((error.code, error.activity_id), (code, activity_id))


class RegistrationTests(RegistrationCase):
    async def test_scheduled(self):
        result = await self.publish()
        self.assertIsInstance(result, ActivityDetail)
        item = result.root
        self.assertEqual(item.status, "confirmed")
        self.assertEqual(item.participant_note, ACTIVITY_REGISTRATION["participant_note"])
        self.assertEqual(item.occurrences[0].starts_at.isoformat(), "2027-01-23T14:00:00+09:00")
        activity, = self.rows("activities")
        self.assertEqual(json.loads(activity["location_json"]), ACTIVITY_REGISTRATION["location"])
        self.assertEqual((activity["cycle_id"], activity["candidate_id"]), (CYCLE_ID, "cand_23"))
        occurrence, = self.rows("activity_occurrences")
        sync, = self.rows("calendar_event_syncs")
        self.assertEqual(sync["occurrence_id"], occurrence["id"])
        self.assertEqual((sync["status"], sync["attempt_count"]), ("pending", 0))
        self.assertFalse(self.rows("api_idempotency_keys"))

    async def test_missing_pair(self):
        for field in ("cycle_id", "candidate_id"):
            await self.check_error(self.publish({**ACTIVITY_REGISTRATION, field: "missing"}),
                                   404, "not_found")

    async def test_unaggregated(self):
        self.db.connection.execute("UPDATE scheduling_cycles SET status='processing'")
        await self.check_error(self.publish(), 409, "candidate_not_ready")

    async def test_no_result(self):
        self.db.connection.execute("DELETE FROM scheduling_candidate_results")
        await self.check_error(self.publish(), 409, "candidate_not_ready")

    async def test_replay_before_duplicate_check(self):
        first = await self.publish(key="save")
        self.db.connection.execute("UPDATE activities SET status='completed'")
        self.assertEqual(await self.publish(key="save"), first)
        record, = self.rows("api_idempotency_keys")
        self.assertEqual(record["response_status"], 201)
        self.assertEqual(json.loads(record["response_json"]), first.model_dump(mode="json"))
        await self.check_error(self.publish(EVENT_REGISTRATION, "save"), 409, "idempotency_key_reused")
        await self.check_error(self.publish(key="other"), 409, "candidate_already_registered", first.root.id)

    async def test_event_multiple_days(self):
        second = {"date": "2027-02-02", "starts_at": "2027-02-01T23:00:00Z",
                  "ends_at": "2027-02-02T10:00:00+09:00"}
        item = (await self.publish({**EVENT_REGISTRATION, "occurrences": [TIMED, UNTIMED, second]})).root
        self.assertEqual(item.location.venue, EVENT_REGISTRATION["location"]["venue"])
        self.assertEqual(str(item.official_event_url), EVENT_REGISTRATION["official_event_url"])
        self.assertEqual(item.google_calendar.status, "pending")
        rows = self.rows("activity_occurrences")
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["starts_at"], "2027-01-24T05:00:00Z")
        self.assertEqual(rows[2]["local_date"], "2027-02-02")
        self.assertEqual({s["occurrence_id"] for s in self.rows("calendar_event_syncs")},
                         {row["id"] for row in rows})
        job, = self.rows("activity_notification_jobs")
        self.assertEqual((job["activity_id"], job["status"], job["attempt_count"]), (item.id, "pending", 0))

    async def test_untimed(self):
        item = await self.publish({**EVENT_REGISTRATION, "occurrences": [UNTIMED]})
        self.assertEqual(item.root.google_calendar.status, "pending")
        sync, = self.rows("calendar_event_syncs")
        self.assertEqual(sync["google_event_id"], sync["occurrence_id"])
        self.assertIsNotNone(sync["next_attempt_at"])

    async def test_calendar_opt_out(self):
        for data in (ACTIVITY_REGISTRATION, {**EVENT_REGISTRATION, "occurrences": [TIMED, UNTIMED]}):
            item = await self.publish({**data, "register_google_calendar": False}, key=data["kind"])
            self.assertIsNone(item.root.google_calendar)
            await self.check_error(self.publish(data, key=data["kind"]), 409, "idempotency_key_reused")
        self.assertFalse(self.rows("calendar_event_syncs"))
        self.assertEqual(len(self.rows("activity_notification_jobs")), 2)
        self.assertEqual(len(self.rows("activity_occurrences")), 3)

    async def test_default_calendar_and_legacy_request_hash(self):
        from hashlib import sha256
        data = ACTIVITY_REGISTRATION.copy()
        del data["register_google_calendar"]
        item = await self.publish(data, key="legacy")
        self.assertEqual(item.root.google_calendar.status, "pending")
        self.assertEqual(await self.publish(key="legacy"), item)
        old = RegisterActivity.model_validate(data).model_dump(mode="json")
        del old["register_google_calendar"]
        digest = sha256(json.dumps(old, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        self.assertEqual(self.rows("api_idempotency_keys")[0]["request_hash"], digest)

    async def test_key_scope(self):
        self.db.connection.execute("""INSERT INTO api_idempotency_keys VALUES
                                      ('a','open_scheduling_cycle','same','hash',201,'{}')""")
        a = await self.publish(EVENT_REGISTRATION, "same")
        b = await self.publish(EVENT_REGISTRATION, "same", "b")
        self.assertNotEqual(a.root.id, b.root.id)

    async def test_racing_replays(self):
        for data in (ACTIVITY_REGISTRATION, EVENT_REGISTRATION):
            key = data["kind"]
            a, b = await asyncio.gather(self.publish(data, key), self.publish(data, key))
            self.assertEqual(a, b)
        self.assertEqual(len(self.rows("activities")), 2)
        self.assertEqual(len(self.rows("activity_notification_jobs")), 2)

    async def test_racing_candidates(self):
        first, second = await asyncio.gather(self.publish(), self.publish(), return_exceptions=True)
        self.assertEqual(second.body.error.code, "candidate_already_registered")
        self.assertEqual(second.body.error.activity_id, first.root.id)
        self.assertEqual(len(self.rows("activities")), 1)

    async def test_racing_different_payloads(self):
        changed = {**EVENT_REGISTRATION, "title": "別イベント"}
        first, second = await asyncio.gather(
            self.publish(EVENT_REGISTRATION, "save"), self.publish(changed, "save"),
            return_exceptions=True,
        )
        self.assertEqual(second.body.error.code, "idempotency_key_reused")
        self.assertEqual([row["id"] for row in self.rows("activities")], [first.root.id])
        self.assertEqual(len(self.rows("calendar_event_syncs")), 1)

    async def test_status_change_before_write(self):
        pending = asyncio.create_task(self.publish(key="save"))
        await asyncio.sleep(0)
        with self.db.connection:
            self.db.connection.execute("UPDATE scheduling_cycles SET status='no_match'")
        await self.check_error(pending, 409, "candidate_not_ready")
        self.assertFalse(self.rows("activities"))
        self.assertFalse(self.rows("api_idempotency_keys"))

    async def test_raw_pyodide_batch(self):
        null = object()
        convert = Mock(side_effect=tuple)
        ffi = SimpleNamespace(JsProxy=(Database, Statement), jsnull=null, to_js=convert)
        batch = Mock()

        async def capture(statements):
            batch(statements)

        with patch.object(sys, "platform", "emscripten"), patch.dict(sys.modules, {"pyodide.ffi": ffi}):
            with patch.object(self.db, "batch", capture):
                await self.publish(EVENT_REGISTRATION)
        convert.assert_called_once()
        statements, = batch.call_args.args
        self.assertIsInstance(statements, tuple)
        self.assertIs(statements[0].params[8], null)
        self.assertIs(statements[0].params[9], null)

    async def test_rollback(self):
        self.db.connection.execute("""CREATE TRIGGER fail_save BEFORE INSERT ON api_idempotency_keys
                                      BEGIN SELECT RAISE(ABORT, 'failed save'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "failed save"):
            await self.publish(key="fail")
        for table in ("activities", "activity_occurrences", "calendar_event_syncs",
                      "activity_notification_jobs", "api_idempotency_keys"):
            self.assertFalse(self.rows(table))

    async def test_validation(self):
        for data in (
            {**ACTIVITY_REGISTRATION, "register_google_calendar": "false"},
            {**ACTIVITY_REGISTRATION, "location": {"venue": "9号館", "room": "405"}},
            {**ACTIVITY_REGISTRATION, "location": {"venue": "9", "room": 405}},
            {**ACTIVITY_REGISTRATION, "occurrences": [TIMED]},
            {**EVENT_REGISTRATION, "official_event_url": "invalid"},
            {**EVENT_REGISTRATION, "occurrences": []},
            # 秒未満は桁数によらず拒否する。7 桁目以降は datetime への変換で切り捨てられる。
            {**EVENT_REGISTRATION, "occurrences": [{**TIMED, "starts_at": "2027-01-24T13:00:00.100+09:00",
                                                    "ends_at": "2027-01-24T13:00:00.200+09:00"}]},
            {**EVENT_REGISTRATION, "occurrences": [{**TIMED, "starts_at": "2027-01-24T13:00:00.0000001+09:00",
                                                    "ends_at": "2027-01-24T13:00:01.0000001+09:00"}]},
        ):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                RegisterActivity.model_validate(data)
        for occurrence in ({**TIMED, "ends_at": None}, {**TIMED, "date": "2027-01-26"},
                           {**TIMED, "ends_at": TIMED["starts_at"]}):
            await self.check_error(self.publish({**EVENT_REGISTRATION, "occurrences": [occurrence]}),
                                   422, "validation_error")
        await self.check_error(self.publish(key=" "), 422, "validation_error")
        self.assertFalse(self.rows("activities"))
