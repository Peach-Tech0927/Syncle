"""PUT /api/scheduling/{cycle_id}/my-response のテスト。

D1 の代わりにマイグレーションを適用した SQLite を使う。行は Workers SDK と同じく
キーと属性の両方で参照できる辞書で返し、batch は1つのトランザクションで実行する。
SQL の 'now' はテストで動かせる時計の時刻に置き換えて実行する。
"""

import asyncio
import json
import sqlite3
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from pydantic import ValidationError

import auth
from api_app import app
from errors import AccessError, ApiFailure
from planned_api import CYCLE_ID
from schemas import ResponseSelection, SavedResponse
from services.scheduling_response import save_my_response

BACKEND = Path(__file__).resolve().parents[1]
OTHER_CYCLE = "sch_202702"
# 回答締切は日本時間 2026-12-19 23:59:59。
DEADLINE = "2026-12-19T14:59:59Z"
NOW = datetime(2026, 12, 15, 10, 30, tzinfo=UTC)
EMAILS = {"a": "a@example.org", "b": "b@example.org", "outsider": "c@example.org", "viewer": "d@example.org"}


class Row(dict):
    """Workers SDK の JsDict と同じく、キーを属性としても参照できる。"""

    __getattr__ = dict.__getitem__


class Statement:
    def __init__(self, database, sql, params=()):
        self.database = database
        self.sql = sql
        self.params = params

    def bind(self, *params):
        return Statement(self.database, self.sql, params)

    def execute(self):
        # D1 と同じく、1つの文の中の 'now' はすべて実行時点の同じ時刻になる。
        # SQLite の時計はミリ秒単位で、古い SQLite は小数6桁の時刻を丸めて次の秒に繰り上げる。
        # 実際の時計と同じく、ミリ秒未満を切り捨てた UTC の時刻を渡す（.999999 は .999 になる）。
        now = self.database.now.replace(tzinfo=None).isoformat(sep=" ", timespec="milliseconds")
        sql = self.sql.replace("'now'", f"'{now}'")
        return Row(results=[Row(row) for row in self.database.connection.execute(sql, self.params)])

    async def all(self):
        return self.execute()

    async def first(self):
        rows = self.execute().results
        return rows[0] if rows else None


class Database:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        for migration in sorted((BACKEND / "migrations").glob("*.sql")):
            self.connection.executescript(migration.read_text(encoding="utf-8"))
        self.batches = 0
        self.now = NOW
        # 書き込みの直前に呼ぶ。受付状態の確認から書き込みまでの間に起きることを再現する。
        self.before_batch = lambda: None

    def prepare(self, sql):
        return Statement(self, sql)

    async def batch(self, statements):
        # 競合するリクエストの読み取りが終わってから書き込む。
        await asyncio.sleep(0)
        self.batches += 1
        self.before_batch()
        with self.connection:
            return [statement.execute() for statement in statements]


class SchedulingCase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = Database()
        db = self.db.connection
        self.addCleanup(db.close)
        db.executemany("INSERT INTO organizers VALUES (?, ?, ?)", [
            ("a", EMAILS["a"], 1), ("b", EMAILS["b"], 1),
            ("outsider", EMAILS["outsider"], 1), ("viewer", EMAILS["viewer"], 0),
        ])
        db.executemany("INSERT INTO scheduling_cycles VALUES (?, ?, ?, 'collecting', ?, ?)", [
            (CYCLE_ID, "2027-01", "2027年1月の対面活動", DEADLINE, "2026-12-20T14:59:59Z"),
            (OTHER_CYCLE, "2027-02", "2027年2月の対面活動", "2027-01-19T14:59:59Z", "2027-01-20T14:59:59Z"),
        ])
        # 候補日は日時順に返すため、登録順を入れ替えておく。
        db.executemany("INSERT INTO scheduling_candidates VALUES (?, ?, ?, ?, ?, NULL)", [
            (CYCLE_ID, f"cand_{day}", f"2027-01-{day}", f"2027-01-{day}T05:00:00Z", f"2027-01-{day}T07:00:00Z")
            for day in (24, 16, 23)
        ] + [(OTHER_CYCLE, "cand_feb", "2027-02-06", "2027-02-06T05:00:00Z", "2027-02-06T07:00:00Z")])
        db.executemany("INSERT INTO scheduling_cycle_members VALUES (?, ?)", [
            (CYCLE_ID, "a"), (CYCLE_ID, "b"), (CYCLE_ID, "viewer"), (OTHER_CYCLE, "a"),
        ])
        db.commit()

    def save(self, ids, organizer="a", cycle_id=CYCLE_ID):
        selection = ResponseSelection(available_candidate_ids=ids)
        return save_my_response(self.db, organizer, cycle_id, selection)

    def answers(self, cycle_id=CYCLE_ID):
        """回答者ごとの (回答日時, 参加可能な候補日ID) を返す。"""
        db = self.db.connection
        responses = db.execute(
            "SELECT organizer_id, submitted_at FROM scheduling_responses WHERE cycle_id = ?", (cycle_id,)
        ).fetchall()
        return {
            organizer: (submitted_at, sorted(row[0] for row in db.execute(
                "SELECT candidate_id FROM scheduling_response_choices WHERE cycle_id = ? AND organizer_id = ?",
                (cycle_id, organizer),
            )))
            for organizer, submitted_at in responses
        }

    def close_cycle(self, status="processing"):
        with self.db.connection:
            self.db.connection.execute("UPDATE scheduling_cycles SET status = ? WHERE id = ?", (status, CYCLE_ID))

    async def check_failure(self, request, status, code):
        with self.assertRaises(ApiFailure) as caught:
            await request
        self.assertEqual((caught.exception.status, caught.exception.body["error"]["code"]), (status, code))


class SaveResponseTests(SchedulingCase):
    async def test_saves_in_candidate_order(self):
        result = await self.save(["cand_24", "cand_16"])
        self.assertEqual(result.model_dump(mode="json"), {
            "my_response": {
                "available_candidate_ids": ["cand_16", "cand_24"],
                "submitted_at": "2026-12-15T19:30:00+09:00",
            },
            "progress": {"submitted": 1, "total": 3},
        })
        self.assertEqual(self.answers(), {"a": ("2026-12-15T10:30:00Z", ["cand_16", "cand_24"])})

    async def test_empty_selection_is_an_answer(self):
        result = await self.save([])
        self.assertEqual(result.my_response.available_candidate_ids, [])
        self.assertEqual(result.progress.submitted, 1)
        self.assertEqual(self.answers(), {"a": ("2026-12-15T10:30:00Z", [])})

    async def test_resubmission_replaces_answer_without_double_count(self):
        await self.save(["cand_16", "cand_23"])
        await self.save(["cand_23"], organizer="b")
        self.db.now = datetime(2026, 12, 16, 3, 0, 0, tzinfo=UTC)
        result = await self.save(["cand_24"])
        self.assertEqual(result.my_response.submitted_at.isoformat(), "2026-12-16T12:00:00+09:00")
        self.assertEqual(result.progress.model_dump(), {"submitted": 2, "total": 3})
        result = await self.save([])
        self.assertEqual(result.progress.submitted, 2)
        self.assertEqual(self.answers(), {
            "a": ("2026-12-16T03:00:00Z", []), "b": ("2026-12-15T10:30:00Z", ["cand_23"]),
        })

    async def test_answers_are_scoped_to_the_cycle(self):
        await self.save(["cand_feb"], cycle_id=OTHER_CYCLE)
        result = await self.save(["cand_16"])
        self.assertEqual(result.progress.model_dump(), {"submitted": 1, "total": 3})
        self.assertEqual(self.answers(OTHER_CYCLE), {"a": ("2026-12-15T10:30:00Z", ["cand_feb"])})

    async def test_unknown_cycle(self):
        await self.check_failure(self.save([], cycle_id="missing"), 404, "not_found")

    async def test_not_in_member_snapshot(self):
        # 回答対象者の確定後に権限を得た運営メンバーは回答できない。
        for organizer, cycle_id in (("outsider", CYCLE_ID), ("b", OTHER_CYCLE)):
            with self.subTest(organizer=organizer), self.assertRaises(AccessError) as caught:
                await self.save([], organizer=organizer, cycle_id=cycle_id)
            self.assertEqual(caught.exception.status, 403)
        self.assertEqual(self.db.batches, 0)

    async def test_closed_statuses(self):
        await self.save(["cand_16"])
        for status in ("processing", "aggregated", "no_match"):
            self.close_cycle(status)
            with self.subTest(status=status):
                await self.check_failure(self.save(["cand_23"]), 409, "answers_closed")
        self.assertEqual(self.answers(), {"a": ("2026-12-15T10:30:00Z", ["cand_16"])})

    async def test_deadline_includes_its_last_second(self):
        # 締切の 23:59:59 中は受け付け、翌日 0:00:00 から締め切る。
        self.db.now = datetime(2026, 12, 19, 14, 59, 59, tzinfo=UTC)
        result = await self.save(["cand_16"])
        self.assertEqual(result.my_response.submitted_at.isoformat(), "2026-12-19T23:59:59+09:00")
        self.db.now = datetime(2026, 12, 19, 15, 0, 0, tzinfo=UTC)
        await self.check_failure(self.save(["cand_23"]), 409, "answers_closed")
        self.assertEqual(self.answers(), {"a": ("2026-12-19T14:59:59Z", ["cand_16"])})

    async def test_fraction_of_the_deadline_second_is_accepted(self):
        # 23:59:59.999999 は締切の秒として受け付け、回答日時は秒に切り捨てる。
        self.db.now = datetime(2026, 12, 19, 14, 59, 59, 999999, tzinfo=UTC)
        result = await self.save(["cand_16"])
        self.assertEqual(result.my_response.submitted_at.isoformat(), "2026-12-19T23:59:59+09:00")
        self.assertEqual(self.answers(), {"a": ("2026-12-19T14:59:59Z", ["cand_16"])})

    async def test_invalid_candidates(self):
        for ids in (["missing"], ["cand_feb"], ["cand_16", "missing"]):
            with self.subTest(ids=ids):
                await self.check_failure(self.save(ids), 422, "validation_error")
        self.assertEqual(self.answers(), {})

    async def test_closed_is_reported_before_invalid_candidates(self):
        self.close_cycle()
        await self.check_failure(self.save(["missing"]), 409, "answers_closed")

    def test_selection_validation(self):
        for data in (
            {}, {"available_candidate_ids": None}, {"available_candidate_ids": "cand_16"},
            {"available_candidate_ids": [16]}, {"available_candidate_ids": ["cand_16", "cand_16"]},
        ):
            with self.subTest(data=data), self.assertRaises(ValidationError):
                ResponseSelection.model_validate(data)


class ConcurrencyTests(SchedulingCase):
    async def test_last_successful_write_wins(self):
        first, second = await asyncio.gather(self.save(["cand_16", "cand_23"]), self.save(["cand_24"]))
        self.assertEqual((first.progress.submitted, second.progress.submitted), (1, 1))
        self.assertEqual(self.answers(), {"a": ("2026-12-15T10:30:00Z", ["cand_24"])})

    async def test_concurrent_organizers_are_counted_once_each(self):
        results = await asyncio.gather(self.save(["cand_16"]), self.save([], organizer="b"),
                                       self.save(["cand_23"], organizer="viewer"))
        self.assertEqual([result.progress.submitted for result in results], [1, 2, 3])
        self.assertEqual(len(self.answers()), 3)

    async def test_closing_between_check_and_write(self):
        await self.save(["cand_16"])
        pending = asyncio.create_task(self.save(["cand_23", "cand_24"]))
        await asyncio.sleep(0)  # 受付状態を確認し終え、書き込みの直前で止まっている。
        self.close_cycle()
        await self.check_failure(pending, 409, "answers_closed")
        self.assertEqual(self.answers(), {"a": ("2026-12-15T10:30:00Z", ["cand_16"])})

    async def test_closing_between_check_and_first_write(self):
        pending = asyncio.create_task(self.save([]))
        await asyncio.sleep(0)
        self.close_cycle("aggregated")
        await self.check_failure(pending, 409, "answers_closed")
        self.assertEqual(self.answers(), {})

    async def test_rollback_keeps_previous_answer(self):
        await self.save(["cand_16"])
        self.db.connection.execute("""CREATE TRIGGER fail_choice BEFORE INSERT ON scheduling_response_choices
                                      WHEN NEW.candidate_id = 'cand_24'
                                      BEGIN SELECT RAISE(ABORT, 'failed choice'); END""")
        self.db.now = datetime(2026, 12, 16, tzinfo=UTC)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "failed choice"):
            await self.save(["cand_23", "cand_24"])
        self.assertEqual(self.answers(), {"a": ("2026-12-15T10:30:00Z", ["cand_16"])})

    async def test_submitted_at_is_the_write_time(self):
        # 受付状態の確認後に時刻が進んでも、書き込んだ時点の時刻を保存して返す。
        written = datetime(2026, 12, 15, 10, 30, 7, 500000, tzinfo=UTC)
        self.db.before_batch = lambda: setattr(self.db, "now", written)
        result = await self.save(["cand_16"])
        self.assertEqual(result.my_response.submitted_at.isoformat(), "2026-12-15T19:30:07+09:00")
        self.assertEqual(self.answers(), {"a": ("2026-12-15T10:30:07Z", ["cand_16"])})

    async def test_deadline_passes_between_check_and_write(self):
        await self.save(["cand_16"])
        # 締切の秒中に受付状態を確認し、翌日 0:00:00 になってから書き込む。
        self.db.now = datetime(2026, 12, 19, 14, 59, 59, 999999, tzinfo=UTC)
        self.db.before_batch = lambda: setattr(self.db, "now", datetime(2026, 12, 19, 15, tzinfo=UTC))
        await self.check_failure(self.save(["cand_23", "cand_24"]), 409, "answers_closed")
        self.assertEqual(self.db.batches, 2)
        self.assertEqual(self.answers(), {"a": ("2026-12-15T10:30:00Z", ["cand_16"])})

    async def test_deadline_passes_before_first_write(self):
        self.db.now = datetime(2026, 12, 19, 14, 59, 59, tzinfo=UTC)
        self.db.before_batch = lambda: setattr(self.db, "now", datetime(2026, 12, 19, 15, 0, 1, tzinfo=UTC))
        await self.check_failure(self.save([]), 409, "answers_closed")
        self.assertEqual(self.answers(), {})

    async def test_raw_pyodide_batch(self):
        convert = Mock(side_effect=list)
        ffi = SimpleNamespace(JsProxy=Database, to_js=convert)
        with patch.object(sys, "platform", "emscripten"), patch.dict(sys.modules, {"pyodide.ffi": ffi}):
            result = await self.save(["cand_23"])
        convert.assert_called_once()
        self.assertEqual(result.progress.submitted, 1)


class HttpTests(SchedulingCase):
    def setUp(self):
        super().setUp()
        self.env = SimpleNamespace(DB=self.db, CF_ACCESS_ISSUER="issuer", CF_ACCESS_AUD="aud")
        self.email = self.enterContext(patch.object(auth, "_verified_email", return_value=EMAILS["a"]))

    async def put(self, data, *, cycle_id=CYCLE_ID, authenticated=True):
        headers = [(b"content-type", b"application/json"), (b"cookie", b"CF_Authorization=ignored")]
        if authenticated:
            headers.append((b"cf-access-jwt-assertion", b"assertion"))
        send = AsyncMock()
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        path = f"/api/scheduling/{cycle_id}/my-response"
        await app(
            dict(type="http", method="PUT", path=path, headers=headers, query_string=b"", env=self.env),
            AsyncMock(return_value={"type": "http.request", "body": body}), send,
        )
        start, response = send.call_args_list
        return start.args[0]["status"], json.loads(response.args[0]["body"])

    def error(self, code, message):
        return {"error": {"code": code, "message": message}}

    async def test_saved(self):
        status, body = await self.put({"available_candidate_ids": ["cand_23", "cand_24"]})
        self.assertEqual((status, body), (200, {
            "my_response": {
                "submitted_at": "2026-12-15T19:30:00+09:00",
                "available_candidate_ids": ["cand_23", "cand_24"],
            },
            "progress": {"submitted": 1, "total": 3},
        }))
        SavedResponse.model_validate(body)
        status, body = await self.put({"available_candidate_ids": []})
        self.assertEqual((status, body["my_response"]["available_candidate_ids"], body["progress"]),
                         (200, [], {"submitted": 1, "total": 3}))

    async def test_identifies_organizer_only_by_access(self):
        # 本文の未定義の項目は無視し、回答者は Access で確認した本人に限る。
        self.email.return_value = EMAILS["b"]
        status, body = await self.put({
            "available_candidate_ids": ["cand_23"], "organizer_id": "a", "email": EMAILS["a"],
        })
        self.assertEqual(status, 200)
        self.assertNotIn("organizer_id", body["my_response"])
        self.assertEqual(self.answers(), {"b": ("2026-12-15T10:30:00Z", ["cand_23"])})

    async def test_unauthenticated(self):
        expected = (401, self.error("unauthenticated", "運営ページでログインしてください。"))
        self.assertEqual(await self.put({"available_candidate_ids": []}, authenticated=False), expected)
        self.email.side_effect = AccessError(401)
        self.assertEqual(await self.put({"available_candidate_ids": []}), expected)
        self.assertEqual(self.answers(), {})

    async def test_forbidden(self):
        expected = (403, self.error("forbidden", "この操作を行う権限がありません。"))
        for email in (EMAILS["viewer"], EMAILS["outsider"], "unknown@example.org"):
            self.email.return_value = email
            with self.subTest(email=email):
                self.assertEqual(await self.put({"available_candidate_ids": []}), expected)
        self.assertEqual(self.answers(), {})

    async def test_not_found(self):
        self.assertEqual(await self.put({"available_candidate_ids": []}, cycle_id="missing"),
                         (404, self.error("not_found", "指定されたデータが見つかりません。")))

    async def test_closed(self):
        self.db.now = datetime(2026, 12, 19, 15, tzinfo=UTC)
        self.assertEqual(await self.put({"available_candidate_ids": []}),
                         (409, self.error("answers_closed", "回答受付は終了しました。")))

    async def test_invalid(self):
        expected = (422, self.error("validation_error", "入力内容を確認してください。"))
        for data in (b"{", {}, {"available_candidate_ids": ["cand_16", "cand_16"]},
                     {"available_candidate_ids": ["cand_feb"]}, {"available_candidate_ids": ["missing"]}):
            with self.subTest(data=data):
                self.assertEqual(await self.put(data), expected)
        self.assertEqual(self.answers(), {})

    def test_openapi(self):
        document = app.openapi()
        op = document["paths"]["/api/scheduling/{cycle_id}/my-response"]["put"]
        self.assertNotIn("x-implementation-status", op)
        self.assertEqual(op["operationId"], "save_scheduling_response")
        self.assertEqual(op["security"], [{"CloudflareAccess": []}])
        parameter, = op["parameters"]
        self.assertEqual((parameter["name"], parameter["in"], parameter["required"]), ("cycle_id", "path", True))
        self.assertEqual(parameter["schema"]["minLength"], 1)
        body = op["requestBody"]["content"]["application/json"]
        self.assertEqual(body["schema"]["$ref"], "#/components/schemas/ResponseSelection")
        examples = {name: example["value"] for name, example in body["examples"].items()}
        self.assertEqual(examples["no_available_dates"], {"available_candidate_ids": []})
        for example in examples.values():
            ResponseSelection.model_validate(example)
        selection = document["components"]["schemas"]["ResponseSelection"]
        self.assertTrue(selection["properties"]["available_candidate_ids"]["uniqueItems"])
        self.assertEqual(set(op["responses"]), {"200", "401", "403", "404", "409", "422"})
        for code, response in op["responses"].items():
            media = response["content"]["application/json"]
            model = "SavedResponse" if code == "200" else "ApiError"
            self.assertEqual(media["schema"]["$ref"], "#/components/schemas/" + model)
            self.assertTrue(media.get("example"))
        SavedResponse.model_validate(op["responses"]["200"]["content"]["application/json"]["example"])
        self.assertEqual(op["responses"]["409"]["content"]["application/json"]["example"]["error"]["code"],
                         "answers_closed")
