import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_registration import RegistrationCase
from planned_api import ACTIVITY_REGISTRATION, EVENT_REGISTRATION
from schemas import ActivityDetail

import auth
from api_app import app


PATH = "/api/organizer/activities"


class RegistrationHttpTests(RegistrationCase):
    def setUp(self):
        super().setUp()
        self.env = SimpleNamespace(DB=self.db, CF_ACCESS_ISSUER="issuer", CF_ACCESS_AUD="aud")
        self.enterContext(patch.object(auth, "_verified_email", return_value="a@example.org"))

    async def post(self, data=ACTIVITY_REGISTRATION, *, key=None, authenticated=True):
        headers = [(b"content-type", b"application/json"), (b"cookie", b"CF_Authorization=ignored")]
        if authenticated:
            headers.append((b"cf-access-jwt-assertion", b"assertion"))
        if key is not None:
            headers.append((b"idempotency-key", key.encode()))
        send = AsyncMock()
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        await app(
            dict(type="http", method="POST", path=PATH, headers=headers, query_string=b"", env=self.env),
            AsyncMock(return_value={"type": "http.request", "body": body}), send,
        )
        start, response = send.call_args_list
        return start.args[0]["status"], json.loads(response.args[0]["body"])

    async def test_requires_assertion(self):
        self.assertEqual(await self.post(authenticated=False), (401, {"error": {
            "code": "unauthenticated", "message": "運営ページでログインしてください。",
        }}))

    async def test_requires_scheduling_permission(self):
        self.db.connection.execute("UPDATE organizers SET access_scheduling=0")
        self.assertEqual(await self.post(), (403, {"error": {
            "code": "forbidden", "message": "この操作を行う権限がありません。",
        }}))
        self.assertFalse(self.rows("activities"))

    async def test_created_and_replayed(self):
        status, item = await self.post(key="create")
        self.assertEqual(status, 201)
        self.assertEqual(ActivityDetail.model_validate(item).root.kind, "activity")
        self.assertEqual(await self.post(key="create"), (201, item))
        self.assertEqual(self.rows("api_idempotency_keys")[0]["organizer_id"], "a")
        self.assertEqual(await self.post(), (409, {"error": {
            "code": "candidate_already_registered", "message": "この候補日は掲載済みです。",
            "activity_id": item["id"],
        }}))

    async def test_event_and_conflicting_key(self):
        status, item = await self.post(EVENT_REGISTRATION, key="event")
        self.assertEqual(status, 201)
        self.assertEqual(item["occurrences"], EVENT_REGISTRATION["occurrences"])
        self.assertEqual(item["google_calendar"], {"status": "pending", "event_url": None})
        self.assertEqual(await self.post(key="event"), (409, {"error": {
            "code": "idempotency_key_reused", "message": "同じキーで異なる内容は登録できません。",
        }}))

    async def test_disabled_calendar(self):
        status, item = await self.post({**ACTIVITY_REGISTRATION, "register_google_calendar": False})
        self.assertEqual(status, 201)
        self.assertIsNone(item["google_calendar"])
        self.assertFalse(self.rows("calendar_event_syncs"))

    async def test_missing_candidate(self):
        self.assertEqual(await self.post({**ACTIVITY_REGISTRATION, "cycle_id": "missing"}),
                         (404, {"error": {"code": "not_found", "message": "指定されたデータが見つかりません。"}}))

    async def test_not_ready(self):
        self.db.connection.execute("DELETE FROM scheduling_candidate_results")
        self.assertEqual(await self.post(), (409, {"error": {
            "code": "candidate_not_ready", "message": "この候補日はまだ掲載できません。",
        }}))

    async def test_invalid_request(self):
        expected = (422, {"error": {"code": "validation_error", "message": "入力内容を確認してください。"}})
        for data in [b"{", {}, {**EVENT_REGISTRATION, "occurrences": []},
                     {**ACTIVITY_REGISTRATION, "title": " "}, {**EVENT_REGISTRATION, "organizer_id": "b"}]:
            with self.subTest(data=data):
                self.assertEqual(await self.post(data), expected)
        self.assertEqual(await self.post(key=""), expected)
        self.assertFalse(self.rows("activities"))

    def test_openapi_registration(self):
        document = app.openapi()
        op = document["paths"][PATH]["post"]
        self.assertNotIn("x-implementation-status", op)
        self.assertEqual(op["operationId"], "register_activity")
        self.assertEqual(op["security"], [{"CloudflareAccess": []}])
        scheme = document["components"]["securitySchemes"]["CloudflareAccess"]
        self.assertEqual((scheme["in"], scheme["name"]), ("cookie", "CF_Authorization"))
        header, = op["parameters"]
        self.assertEqual((header["in"], header["name"], header["required"]),
                         ("header", "Idempotency-Key", False))
        self.assertEqual(header["schema"]["minLength"], 1)
        self.assertTrue(header["example"])
        body = op["requestBody"]["content"]["application/json"]
        self.assertEqual(body["schema"]["$ref"], "#/components/schemas/RegisterActivity")
        self.assertEqual(body["examples"]["activity"]["value"], ACTIVITY_REGISTRATION)
        self.assertEqual(body["examples"]["event"]["value"], EVENT_REGISTRATION)
        self.assertEqual(set(op["responses"]), {"201", "401", "403", "404", "409", "422"})
        examples = op["responses"]["201"]["content"]["application/json"]["examples"]
        self.assertEqual(set(examples), {"activity", "event"})
        for example in examples.values():
            ActivityDetail.model_validate(example["value"])
        for code, response in op["responses"].items():
            media = response["content"]["application/json"]
            model = "ActivityDetail" if code == "201" else "ApiError"
            self.assertEqual(media["schema"]["$ref"], "#/components/schemas/" + model)
            self.assertTrue(media.get("examples") or media.get("example"))
