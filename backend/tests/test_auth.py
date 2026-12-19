"""Cloudflare Access の認証と GET /api/me のテスト。

D1 の代わりにマイグレーションを適用した SQLite を使う。JWT はテストごとに Node.js の
Web Crypto で生成した一時鍵で署名し、Worker の公開鍵取得と Web Crypto の呼び出しを置き換える。
"""

import base64
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import Depends, FastAPI

from api_app import app
from auth import Organizer, require_scheduling_organizer
from errors import AccessError, handle_access_error

BACKEND = Path(__file__).resolve().parents[1]
ISSUER = "https://team.cloudflareaccess.com"
EMAIL = "organizer@example.com"


def node(script, data=None):
    return json.loads(subprocess.check_output(
        ["node", "--input-type=module", "-e",
         "import fs from 'node:fs'; const input = JSON.parse(fs.readFileSync(0));" + script],
        input=json.dumps(data).encode(),
    ))


def encode(value):
    return base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()


class SubtleCrypto:
    """Run the Worker's Web Crypto calls in Node during CPython tests."""

    async def importKey(self, fmt, key, algorithm, extractable, usages):
        return [fmt, key, algorithm, extractable, usages]

    async def verify(self, algorithm, key, signature, data):
        return node("""
            const [alg, args, sig, data] = input;
            const key = await crypto.subtle.importKey(...args);
            console.log(await crypto.subtle.verify(alg, key, Buffer.from(sig), Buffer.from(data)));
        """, [algorithm, key, list(signature), list(data)])


class AuthTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.private, cls.public = node("""
            const pair = await crypto.subtle.generateKey({
                name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048,
                publicExponent: new Uint8Array([1,0,1]), hash: 'SHA-256'
            }, true, ['sign','verify']);
            console.log(JSON.stringify(await Promise.all(
                [pair.privateKey, pair.publicKey].map(k => crypto.subtle.exportKey('jwk', k))
            )));
        """)

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        for migration in sorted((BACKEND / "migrations").glob("*.sql")):
            self.db.executescript(migration.read_text(encoding="utf-8"))
        self.db.execute("INSERT INTO organizers VALUES ('org1', ?, 1)", (EMAIL,))
        self.db.row_factory = sqlite3.Row

        def prepare(sql):
            def bind(email):
                row = self.db.execute(sql, (email,)).fetchone()
                return SimpleNamespace(first=AsyncMock(return_value=SimpleNamespace(**row) if row else None))
            return SimpleNamespace(bind=bind)

        self.env = SimpleNamespace(CF_ACCESS_ISSUER=ISSUER, CF_ACCESS_AUD="app",
                                   DB=SimpleNamespace(prepare=Mock(side_effect=prepare)))
        self.fetch = AsyncMock(return_value=SimpleNamespace(
            ok=True, json=AsyncMock(return_value={"keys": [dict(self.public, kid="current")]}),
        ))
        self.enterContext(patch.dict(sys.modules, {
            "workers": SimpleNamespace(fetch=self.fetch),
            "js": SimpleNamespace(crypto=SimpleNamespace(subtle=SubtleCrypto()),
                                  Object=SimpleNamespace(fromEntries=dict)),
            "pyodide.ffi": SimpleNamespace(to_js=lambda value, **kwargs: value),
        }))

    def token(self, *, alg="RS256", kid="current", **claims):
        payload = dict(iss=ISSUER, aud=["app"], exp=int(time.time()) + 300, email=EMAIL)
        payload.update(claims)
        data = encode(dict(alg=alg, kid=kid)) + "." + encode(payload)
        signature = node("""
            const alg = {name:'RSASSA-PKCS1-v1_5', hash:'SHA-256'};
            const key = await crypto.subtle.importKey('jwk', input[0], alg, false, ['sign']);
            const sig = await crypto.subtle.sign(alg, key, Buffer.from(input[1]));
            console.log(JSON.stringify(Buffer.from(sig).toString('base64url')));
        """, [self.private, data])
        return data + "." + signature

    async def request(self, token=None, *, target=app, path="/api/me", extra_headers=()):
        headers = [(b"cf-access-authenticated-user-email", EMAIL.encode()),
                   (b"cookie", b"CF_Authorization=ignored")]
        if token is not None:
            headers.append((b"cf-access-jwt-assertion", token.encode()))
        headers.extend(extra_headers)
        send = AsyncMock()
        await target(dict(type="http", method="GET", path=path, headers=headers,
                          query_string=b"month=2027-01", env=self.env), AsyncMock(), send)
        start, body = send.call_args_list
        self.assertIn((b"cache-control", b"private, no-store"), start.args[0]["headers"])
        return start.args[0]["status"], json.loads(body.args[0]["body"])

    async def assert_unauthorized(self, token):
        self.assertEqual(await self.request(token), (401, {"error": {
            "code": "unauthenticated", "message": "運営ページでログインしてください。",
        }}))
        self.env.DB.prepare.assert_not_called()

    async def test_missing_assertion(self):
        await self.assert_unauthorized(None)

    async def test_ambiguous_identity_is_rejected(self):
        second = (b"cf-access-jwt-assertion", self.token(email="other@example.com").encode())
        self.assertEqual((await self.request(self.token(), extra_headers=[second]))[0], 401)
        self.env.DB.prepare.assert_not_called()

    async def test_invalid_header(self):
        for token in ["invalid", self.token(alg="HS256"), self.token(kid="unknown")]:
            await self.assert_unauthorized(token)

    async def test_bad_signature(self):
        header, payload, sig = self.token().split(".")
        await self.assert_unauthorized(f"{header}.{payload}.{'B' if sig[0]=='A' else 'A'}{sig[1:]}")

    async def test_wrong_issuer(self):
        await self.assert_unauthorized(self.token(iss="https://other.cloudflareaccess.com"))

    async def test_wrong_audience(self):
        for aud in ["another-app", ["other"], None]:
            await self.assert_unauthorized(self.token(aud=aud))

    async def test_invalid_times(self):
        for claims in [{"exp": 1}, {"exp": None}, {"nbf": time.time() + 300}]:
            await self.assert_unauthorized(self.token(**claims))

    async def test_invalid_email(self):
        for email in [None, "", "invalid", "a @example.com"]:
            await self.assert_unauthorized(self.token(email=email))

    async def test_missing_config(self):
        del self.env.CF_ACCESS_AUD
        await self.assert_unauthorized(self.token())

    async def test_untrusted_issuer_configuration(self):
        self.env.CF_ACCESS_ISSUER = "https://team.cloudflareaccess.com.example.org"
        await self.assert_unauthorized(self.token(iss=self.env.CF_ACCESS_ISSUER))
        self.fetch.assert_not_awaited()

    async def test_certs_unavailable(self):
        self.fetch.side_effect = OSError()
        await self.assert_unauthorized(self.token())

    async def test_unknown_organizer(self):
        self.assertEqual(await self.request(self.token(email="other@example.com")), (403, {
            "error": {"code": "forbidden", "message": "この操作を行う権限がありません。"},
        }))

    async def test_me(self):
        self.assertEqual(await self.request(self.token(aud="app")), (200, {
            "email": EMAIL, "permissions": {"access_scheduling": True},
        }))
        self.assertEqual(self.fetch.await_args.args[0], ISSUER + "/cdn-cgi/access/certs")

    async def test_me_without_permission(self):
        self.db.execute("UPDATE organizers SET access_scheduling=0")
        self.assertEqual(await self.request(self.token()), (200, {
            "email": EMAIL, "permissions": {"access_scheduling": False},
        }))

    async def test_revoked_access_blocks_both_pages_with_a_still_valid_token(self):
        token = self.token()
        self.assertEqual((await self.request(token))[0], 200)
        self.db.execute("UPDATE organizers SET access_scheduling=0")
        for path in ("/api/scheduling", "/api/organizer/activity-candidates"):
            with self.subTest(path=path):
                status, data = await self.request(token, path=path)
                self.assertEqual((status, data["error"]["code"]), (403, "forbidden"))

    async def test_scheduling_dependency(self):
        probe = FastAPI()
        probe.add_exception_handler(AccessError, handle_access_error)

        @probe.get("/api/me")
        async def identity(organizer: Organizer = Depends(require_scheduling_organizer)):
            return organizer.id

        token = self.token()
        self.assertEqual(await self.request(token, target=probe), (200, "org1"))
        self.db.execute("UPDATE organizers SET access_scheduling=0")
        self.assertEqual((await self.request(token, target=probe))[0], 403)

    def test_openapi(self):
        schema = app.openapi()
        operation = schema["paths"]["/api/me"]["get"]
        self.assertNotIn("x-implementation-status", operation)
        self.assertEqual(operation["security"], [{"CloudflareAccess": []}])
        self.assertEqual(set(operation["responses"]), {"200", "401", "403"})
        scheme = schema["components"]["securitySchemes"]["CloudflareAccess"]
        self.assertEqual((scheme["in"], scheme["name"]), ("cookie", "CF_Authorization"))
