"""調整回の詳細 API と、定期集計の結果を取得するテスト。

D1 の代わりに、マイグレーションを適用した SQLite を使う。Cloudflare Access の署名検証は
test_auth.py で確認しているため、ここでは検証済みのメールアドレスだけを置き換える。
"""

import asyncio
import json
import sqlite3
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import auth
from api_app import app
from planned_api import PLANNED_PATHS, CycleEnvelope
from routers.scheduling_detail import CYCLE_EXAMPLES
from scheduled import run_scheduled
from services.activity_candidates import list_activity_candidates

BACKEND = Path(__file__).resolve().parents[1]
CYCLE = "sch_202701"
OTHER_CYCLE = "sch_202702"
AFTER_DEADLINE = datetime.fromisoformat("2026-12-20T00:05:00+09:00")
NOT_FOUND = {"error": {"code": "not_found", "message": "指定されたデータが見つかりません。"}}
UNAUTHORIZED = {"error": {"code": "unauthenticated", "message": "運営ページでログインしてください。"}}
FORBIDDEN = {"error": {"code": "forbidden", "message": "この操作を行う権限がありません。"}}
VALIDATION_ERROR = {"error": {"code": "validation_error", "message": "入力内容を確認してください。"}}
CLASSROOM = {"type": "classroom", "venue": "9", "room": "405"}


class Statement:
    """D1 の prepare().bind() と first()・all() を SQLite で再現する。"""

    def __init__(self, connection, sql, params=()):
        self.connection, self.sql, self.params = connection, sql, params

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
        with self.connection:
            self.execute()


class Database:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        for migration in sorted((BACKEND / "migrations").glob("*.sql")):
            self.connection.executescript(migration.read_text(encoding="utf-8"))

    def prepare(self, sql):
        return Statement(self.connection, sql)

    async def batch(self, statements):
        # 集計が同時に始まっても、各バッチは D1 と同様に一括で実行する。
        await asyncio.sleep(0)
        with self.connection:
            for statement in statements:
                statement.execute()


class SchedulingDetailTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Database()
        self.addCleanup(self.db.connection.close)
        self.email = "a@example.org"
        self.enterContext(patch.object(auth, "_verified_email", side_effect=lambda *_: self.email))
        self.env = SimpleNamespace(DB=self.db, CF_ACCESS_ISSUER="issuer", CF_ACCESS_AUD="aud")
        self.execute("""INSERT INTO organizers VALUES
                        ('a', 'a@example.org', 1), ('b', 'b@example.org', 1),
                        ('c', 'c@example.org', 1), ('new', 'new@example.org', 1),
                        ('viewer', 'viewer@example.org', 0)""")
        # 締切は UTC で保存する。回答締切は 2026-12-19T23:59:59+09:00。
        self.execute("""INSERT INTO scheduling_cycles VALUES
                        (?, '2027-01', '2027年1月の対面活動', 'collecting',
                         '2026-12-19T14:59:59Z', '2026-12-20T14:59:59Z'),
                        (?, '2027-02', '2027年2月の対面活動', 'collecting',
                         '2027-01-19T14:59:59Z', '2027-01-20T14:59:59Z')""", CYCLE, OTHER_CYCLE)
        # 開催順と異なる順で登録する。cand_16 は日本時間で1月16日、UTC では前日に始まる。
        self.execute("""INSERT INTO scheduling_candidates VALUES
                        (?, 'cand_24', '2027-01-24', '2027-01-24T05:00:00Z', '2027-01-24T07:00:00Z', NULL),
                        (?, 'cand_16', '2027-01-16', '2027-01-15T15:30:00Z', '2027-01-15T17:00:00Z', ?),
                        (?, 'cand_23', '2027-01-23', '2027-01-23T05:00:00Z', '2027-01-23T07:00:00Z', NULL),
                        (?, 'cand_feb', '2027-02-06', '2027-02-06T05:00:00Z', '2027-02-06T07:00:00Z', NULL)""",
                     CYCLE, CYCLE, json.dumps(CLASSROOM), CYCLE, OTHER_CYCLE)
        self.execute("""INSERT INTO scheduling_cycle_members VALUES
                        (?, 'a'), (?, 'b'), (?, 'c'), (?, 'a'), (?, 'new')""",
                     CYCLE, CYCLE, CYCLE, OTHER_CYCLE, OTHER_CYCLE)

    def execute(self, sql, *params):
        with self.db.connection:
            self.db.connection.execute(sql, params)

    def respond(self, cycle, organizer, submitted_at, *candidates):
        self.execute("INSERT INTO scheduling_responses VALUES (?, ?, ?)", cycle, organizer, submitted_at)
        for candidate in candidates:
            self.execute("INSERT INTO scheduling_response_choices VALUES (?, ?, ?)",
                         cycle, organizer, candidate)

    def aggregate(self, status, *eligible):
        self.execute("UPDATE scheduling_cycles SET status = ? WHERE id = ?", status, CYCLE)
        for candidate in eligible:
            self.execute("INSERT INTO scheduling_candidate_results VALUES (?, ?, 2)", CYCLE, candidate)

    async def get(self, cycle_id=CYCLE, *, authenticated=True):
        headers = [(b"cookie", b"CF_Authorization=ignored")]
        if authenticated:
            headers.append((b"cf-access-jwt-assertion", b"assertion"))
        send = AsyncMock()
        await app(
            dict(type="http", method="GET", path=f"/api/scheduling/{cycle_id}", headers=headers,
                 query_string=b"", env=self.env),
            AsyncMock(return_value={"type": "http.request", "body": b""}), send,
        )
        start, response = send.call_args_list
        return start.args[0]["status"], json.loads(response.args[0]["body"])

    async def cycle(self, cycle_id=CYCLE):
        status, body = await self.get(cycle_id)
        self.assertEqual(status, 200, body)
        CycleEnvelope.model_validate(body)
        return body["cycle"]

    async def test_collecting_without_my_response(self):
        self.assertEqual(await self.cycle(), {
            "id": CYCLE,
            "kind": "activity",
            "title": "2027年1月の対面活動",
            "status": "collecting",
            "target_month": "2027-01",
            "answer_deadline_at": "2026-12-19T23:59:59+09:00",
            "decision_deadline_at": "2026-12-20T23:59:59+09:00",
            "candidates": [
                {"id": "cand_16", "starts_at": "2027-01-16T00:30:00+09:00",
                 "ends_at": "2027-01-16T02:00:00+09:00", "location": CLASSROOM},
                {"id": "cand_23", "starts_at": "2027-01-23T14:00:00+09:00",
                 "ends_at": "2027-01-23T16:00:00+09:00", "location": None},
                {"id": "cand_24", "starts_at": "2027-01-24T14:00:00+09:00",
                 "ends_at": "2027-01-24T16:00:00+09:00", "location": None},
            ],
            "progress": {"submitted": 0, "total": 3},
            "my_response": None,
            "result": None,
        })

    async def test_my_response_is_isolated(self):
        # 選択の登録順と異なり、応答は候補日の開催順に並ぶ。
        self.respond(CYCLE, "a", "2026-12-15T10:30:00Z", "cand_24", "cand_16")
        self.respond(CYCLE, "b", "2026-12-16T00:00:00Z", "cand_23")
        self.respond(OTHER_CYCLE, "a", "2027-01-10T00:00:00Z", "cand_feb")
        cycle = await self.cycle()
        self.assertEqual(cycle["my_response"], {
            "submitted_at": "2026-12-15T19:30:00+09:00",
            "available_candidate_ids": ["cand_16", "cand_24"],
        })
        self.assertEqual(cycle["progress"], {"submitted": 2, "total": 3})

        other = await self.cycle(OTHER_CYCLE)
        self.assertEqual([item["id"] for item in other["candidates"]], ["cand_feb"])
        self.assertEqual(other["my_response"]["available_candidate_ids"], ["cand_feb"])
        self.assertEqual(other["progress"], {"submitted": 1, "total": 2})

    async def test_submitted_without_available_dates(self):
        self.respond(CYCLE, "a", "2026-12-15T10:30:00Z")
        self.respond(CYCLE, "b", "2026-12-16T00:00:00Z", "cand_23")
        self.assertEqual((await self.cycle())["my_response"], {
            "submitted_at": "2026-12-15T19:30:00+09:00", "available_candidate_ids": [],
        })

    async def test_cron_counts_unanimous_candidates_once(self):
        self.respond(CYCLE, "a", "2026-12-17T10:30:00Z", "cand_16", "cand_23", "cand_24")
        self.respond(CYCLE, "b", "2026-12-18T10:30:00Z", "cand_16", "cand_23")
        self.respond(CYCLE, "c", "2026-12-19T14:59:59Z", "cand_16", "cand_23")

        await run_scheduled(self.env, datetime.fromisoformat("2026-12-19T23:05:00+09:00"))
        await run_scheduled(self.env, datetime.fromisoformat("2026-12-20T00:04:00+09:00"))
        self.assertEqual((await self.cycle())["status"], "collecting")

        await asyncio.gather(run_scheduled(self.env, AFTER_DEADLINE), run_scheduled(self.env, AFTER_DEADLINE))
        await run_scheduled(self.env, AFTER_DEADLINE)
        cycle = await self.cycle()
        self.assertEqual(cycle["status"], "aggregated")
        self.assertEqual(cycle["result"], {"eligible_candidate_ids": ["cand_16", "cand_23"]})
        candidates = (await list_activity_candidates(self.db, "2027-01")).items
        self.assertEqual([(item.candidate_id, item.available_count) for item in candidates],
                         [("cand_16", 3), ("cand_23", 3)])
        self.assertEqual((await self.cycle(OTHER_CYCLE))["status"], "collecting")

    async def test_cron_excludes_late_response(self):
        self.respond(CYCLE, "a", "2026-12-19T14:59:59Z", "cand_23")
        self.respond(CYCLE, "b", "2026-12-19T14:59:59Z", "cand_23")
        self.respond(CYCLE, "c", "2026-12-19T15:00:00Z", "cand_23")

        await run_scheduled(self.env, AFTER_DEADLINE)
        cycle = await self.cycle()
        self.assertEqual(cycle["status"], "no_match")
        self.assertEqual(cycle["result"], {"reason": "no_eligible_candidate"})
        self.assertEqual((await list_activity_candidates(self.db, "2027-01")).items, [])

    async def test_cron_retries_after_final_update_fails(self):
        for organizer in ("a", "b", "c"):
            self.respond(CYCLE, organizer, "2026-12-19T14:59:59Z", "cand_23")
        self.execute("""CREATE TRIGGER fail_finish BEFORE UPDATE ON scheduling_cycles
                        WHEN NEW.status = 'aggregated'
                        BEGIN SELECT RAISE(ABORT, 'test failure'); END""")

        await run_scheduled(self.env, AFTER_DEADLINE)
        self.assertEqual((await self.cycle())["status"], "processing")
        result_count = self.db.connection.execute("SELECT COUNT(*) FROM scheduling_candidate_results").fetchone()[0]
        self.assertEqual(result_count, 0)

        self.execute("DROP TRIGGER fail_finish")
        await run_scheduled(self.env, datetime.fromisoformat("2026-12-20T01:05:00+09:00"))
        self.assertEqual((await self.cycle())["result"], {"eligible_candidate_ids": ["cand_23"]})

    async def test_organizer_outside_members_can_view(self):
        # 受付開始後に追加された運営は、回答対象者に含まれないが閲覧できる。
        self.respond(CYCLE, "a", "2026-12-15T10:30:00Z", "cand_23")
        self.execute("INSERT INTO organizers VALUES ('later', 'later@example.org', 1)")
        self.email = "later@example.org"
        cycle = await self.cycle()
        self.assertIsNone(cycle["my_response"])
        self.assertEqual(cycle["progress"], {"submitted": 1, "total": 3})

    async def test_result_by_status(self):
        # 締切を過ぎていても、保存されている状態をそのまま返す。
        self.assertIsNone((await self.cycle())["result"])
        self.aggregate("processing")
        cycle = await self.cycle()
        self.assertEqual((cycle["status"], cycle["result"]), ("processing", None))

        self.aggregate("aggregated", "cand_24", "cand_16")
        cycle = await self.cycle()
        self.assertEqual(cycle["status"], "aggregated")
        self.assertEqual(cycle["result"], {"eligible_candidate_ids": ["cand_16", "cand_24"]})

    async def test_no_match(self):
        self.aggregate("no_match")
        cycle = await self.cycle()
        self.assertEqual((cycle["status"], cycle["result"]),
                         ("no_match", {"reason": "no_eligible_candidate"}))

    async def test_unknown_cycle(self):
        self.assertEqual(await self.get("missing"), (404, NOT_FOUND))

    async def test_requires_assertion(self):
        self.assertEqual(await self.get(authenticated=False), (401, UNAUTHORIZED))

    async def test_requires_scheduling_permission(self):
        for email in ("viewer@example.org", "unknown@example.org"):
            self.email = email
            with self.subTest(email=email):
                self.assertEqual(await self.get(), (403, FORBIDDEN))

    async def test_setup_path_is_not_a_cycle(self):
        # GET /api/scheduling/setup は回答受付の準備に届き、調整回の詳細として探さない。
        self.assertEqual(await self.get("setup", authenticated=False), (401, UNAUTHORIZED))
        self.assertEqual(await self.get("setup"), (422, VALIDATION_ERROR))

    def test_openapi(self):
        document = app.openapi()
        op = document["paths"]["/api/scheduling/{cycle_id}"]["get"]
        self.assertNotIn("x-implementation-status", op)
        self.assertNotIn("/api/scheduling/{cycle_id}", PLANNED_PATHS)
        self.assertEqual(op["operationId"], "get_scheduling_cycle")
        self.assertEqual(op["security"], [{"CloudflareAccess": []}])
        parameter, = op["parameters"]
        self.assertEqual((parameter["name"], parameter["in"], parameter["required"]),
                         ("cycle_id", "path", True))
        self.assertEqual(set(op["responses"]), {"200", "401", "403", "404"})
        media = op["responses"]["200"]["content"]["application/json"]
        self.assertEqual(media["schema"]["$ref"], "#/components/schemas/CycleEnvelope")
        self.assertEqual({name: item["value"] for name, item in media["examples"].items()}, CYCLE_EXAMPLES)
        for example in CYCLE_EXAMPLES.values():
            CycleEnvelope.model_validate(example)
        self.assertIsNone(CYCLE_EXAMPLES["collecting"]["cycle"]["my_response"])
        self.assertNotIn("can_answer", CYCLE_EXAMPLES["collecting"]["cycle"])
        self.assertNotIn("can_answer", document["components"]["schemas"]["Cycle"]["properties"])
        for code in ("401", "403", "404"):
            error = op["responses"][code]["content"]["application/json"]
            self.assertEqual(error["schema"]["$ref"], "#/components/schemas/ApiError")
        # 固定のパスは調整回の詳細とは別の操作として残る。
        self.assertEqual(document["paths"]["/api/scheduling/setup"]["get"]["operationId"],
                         "get_scheduling_setup")
