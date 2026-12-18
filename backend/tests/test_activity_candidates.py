import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_registration import RegistrationCase
from planned_api import ACTIVITY_CANDIDATES, ACTIVITY_REGISTRATION, CYCLE_ID
from schemas import RegistrationCandidateList

import auth
from api_app import app

PATH = "/api/organizer/activity-candidates"
UNREGISTERED_23 = {
    "cycle_id": CYCLE_ID, "candidate_id": "cand_23", "title": "January",
    "starts_at": "2027-01-23T14:00:00+09:00", "ends_at": "2027-01-23T16:00:00+09:00",
    "available_count": 5, "registration_status": "unregistered", "activity_id": None,
}


class ActivityCandidatesTests(RegistrationCase):
    def setUp(self):
        super().setUp()
        self.env = SimpleNamespace(DB=self.db, CF_ACCESS_ISSUER="issuer", CF_ACCESS_AUD="aud")
        self.enterContext(patch.object(auth, "_verified_email", return_value="a@example.org"))

    def execute(self, sql, *params):
        self.db.connection.execute(sql, params)
        self.db.connection.commit()

    def add_cycle(self, cycle_id, month, status, candidates):
        """候補日 (id, 日付, 開始UTC時刻, 集計人数) を登録する。人数が None なら集計結果に含めない。"""
        self.execute("INSERT INTO scheduling_cycles VALUES (?, ?, ?, ?, 'x', 'y')",
                     cycle_id, month, f"title {month}", status)
        for candidate_id, day, hour, count in candidates:
            self.execute("INSERT INTO scheduling_candidates VALUES (?, ?, ?, ?, ?, NULL)",
                         cycle_id, candidate_id, day, f"{day}T{hour}:00:00Z", f"{day}T{hour}:30:00Z")
            if count is not None:
                self.execute("INSERT INTO scheduling_candidate_results VALUES (?, ?, ?)",
                             cycle_id, candidate_id, count)

    async def get(self, query=b"month=2027-01", *, authenticated=True):
        headers = [(b"cookie", b"CF_Authorization=ignored")]
        if authenticated:
            headers.append((b"cf-access-jwt-assertion", b"assertion"))
        send = AsyncMock()
        await app(
            dict(type="http", method="GET", path=PATH, headers=headers, query_string=query, env=self.env),
            AsyncMock(return_value={"type": "http.request", "body": b""}), send,
        )
        start, response = send.call_args_list
        return start.args[0]["status"], json.loads(response.args[0]["body"])

    async def test_requires_assertion(self):
        self.assertEqual(await self.get(authenticated=False), (401, {"error": {
            "code": "unauthenticated", "message": "運営ページでログインしてください。",
        }}))
        self.assertEqual((await self.get(b"month=bad", authenticated=False))[0], 401)

    async def test_requires_scheduling_permission(self):
        self.execute("UPDATE organizers SET access_scheduling=0")
        self.assertEqual(await self.get(), (403, {"error": {
            "code": "forbidden", "message": "この操作を行う権限がありません。",
        }}))

    async def test_unregistered_organizer_is_forbidden(self):
        self.execute("DELETE FROM organizers WHERE id='a'")
        self.assertEqual((await self.get())[0], 403)

    async def test_invalid_month(self):
        expected = (422, {"error": {"code": "validation_error", "message": "入力内容を確認してください。"}})
        for query in [b"", b"month=", b"month=2027-13", b"month=2027-1", b"month=0000-01",
                      "month=２０２７-01".encode()]:
            with self.subTest(query=query):
                self.assertEqual(await self.get(query), expected)

    async def test_aggregated_candidates(self):
        # 回答対象者に含まれない運営でも取得できる（scheduling_cycle_members は空）。
        self.assertEqual(await self.get(), (200, {"month": "2027-01", "items": [UNREGISTERED_23]}))

    async def test_saved_counts_sorted_and_registration_status(self):
        self.add_cycle("sch_2020", "2020-01", "aggregated", [
            ("late", "2020-01-20", "01", 2), ("early", "2020-01-05", "09", 0), ("dropped", "2020-01-10", "01", None),
        ])
        self.execute("INSERT INTO activities (id, kind, title, status, cycle_id, candidate_id) "
                     "VALUES ('act_late', 'activity', 'x', 'confirmed', 'sch_2020', 'late')")
        # 回答の選択行があっても、保存済みの集計人数を返す。
        self.execute("INSERT INTO scheduling_cycle_members VALUES ('sch_2020', 'b')")
        self.execute("INSERT INTO scheduling_responses VALUES ('sch_2020', 'b', 'z')")
        self.execute("INSERT INTO scheduling_response_choices VALUES ('sch_2020', 'b', 'early')")

        status, body = await self.get(b"month=2020-01")
        self.assertEqual(status, 200)
        RegistrationCandidateList.model_validate(body)
        self.assertEqual(body["month"], "2020-01")
        self.assertEqual(
            [(i["candidate_id"], i["starts_at"], i["available_count"], i["registration_status"], i["activity_id"])
             for i in body["items"]],
            [("early", "2020-01-05T18:00:00+09:00", 0, "unregistered", None),
             ("late", "2020-01-20T10:00:00+09:00", 2, "registered", "act_late")],
        )
        self.assertEqual({i["title"] for i in body["items"]}, {"title 2020-01"})

    async def test_not_aggregated_or_empty_months_return_no_items(self):
        for month, status in [("2027-02", "collecting"), ("2027-03", "processing"), ("2027-04", "no_match")]:
            self.add_cycle(f"sch_{month}", month, status, [("c", f"{month}-10", "01", 3)])
        self.add_cycle("sch_2027-05", "2027-05", "aggregated", [("c", "2027-05-10", "01", None)])
        for month in ["2027-02", "2027-03", "2027-04", "2027-05", "2027-06"]:
            with self.subTest(month=month):
                self.assertEqual(await self.get(f"month={month}".encode()), (200, {"month": month, "items": []}))

    async def test_other_months_are_excluded(self):
        self.add_cycle("sch_202612", "2026-12", "aggregated", [("c", "2026-12-31", "14", 4)])
        self.add_cycle("sch_202702", "2027-02", "aggregated", [("c", "2027-02-01", "00", 4)])
        self.assertEqual(await self.get(), (200, {"month": "2027-01", "items": [UNREGISTERED_23]}))

    async def test_registered_after_publish(self):
        detail = (await self.publish()).root
        self.assertEqual(await self.get(), (200, {"month": "2027-01", "items": [{
            **UNREGISTERED_23, "registration_status": "registered", "activity_id": detail.id,
        }]}))

    def test_openapi(self):
        document = app.openapi()
        op = document["paths"][PATH]["get"]
        self.assertNotIn("x-implementation-status", op)
        self.assertEqual(op["operationId"], "list_activity_registration_candidates")
        self.assertEqual(op["security"], [{"CloudflareAccess": []}])
        month, = op["parameters"]
        self.assertEqual((month["in"], month["name"], month["required"]), ("query", "month", True))
        self.assertEqual(set(op["responses"]), {"200", "401", "403", "422"})
        ok = op["responses"]["200"]["content"]["application/json"]
        self.assertEqual(ok["schema"]["$ref"], "#/components/schemas/RegistrationCandidateList")
        self.assertEqual(ok["example"], ACTIVITY_CANDIDATES)
        self.assertIsNone(ok["example"]["items"][0]["activity_id"])
        RegistrationCandidateList.model_validate(ok["example"])
        for code in ["401", "403", "422"]:
            media = op["responses"][code]["content"]["application/json"]
            self.assertEqual(media["schema"]["$ref"], "#/components/schemas/ApiError")
            self.assertIn("example", media)
