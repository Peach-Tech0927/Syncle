import json
import sys
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs

import google_calendar_client as google

EVENT = {"id": "abcd1234", "summary": "交流会"}
LINK = "https://calendar.google.com/calendar/event?eid=abcd1234"


def response(status, data):
    return SimpleNamespace(status=status, text=AsyncMock(return_value=json.dumps(data)))


class GoogleCalendarClientTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = google.GoogleCalendarClient("team@group.calendar.google.com", "private key")
        self.fetch = AsyncMock()
        self.enterContext(patch.dict(sys.modules, {"workers": SimpleNamespace(fetch=self.fetch)}))
        self.sign = self.enterContext(patch.object(google, "_assertion", return_value="signed"))
        self.auth = response(200, {"access_token": "token"})

    async def test_duplicate_id_reuses_link_after_lookup(self):
        self.fetch.side_effect = [self.auth, response(409, {}), response(200, {**EVENT, "htmlLink": LINK})]
        self.assertEqual(await self.client.ensure_event(EVENT, retry=False), LINK)
        auth, insert, lookup = self.fetch.await_args_list
        self.assertEqual(auth.args, (google.TOKEN_URL,))
        self.assertNotIn("Authorization", auth.kwargs["headers"])
        self.assertEqual(parse_qs(auth.kwargs["body"]), {
            "grant_type": ["urn:ietf:params:oauth:grant-type:jwt-bearer"], "assertion": ["signed"],
        })
        self.assertEqual(insert.args, (google.CALENDARS_URL + "/team%40group.calendar.google.com/events",))
        self.assertEqual(json.loads(insert.kwargs["body"]), EVENT)
        self.assertEqual(lookup.args, (insert.args[0] + "/" + EVENT["id"],))
        self.assertNotIn("body", lookup.kwargs)
        for request in [insert, lookup]:
            self.assertEqual(request.kwargs["headers"]["Authorization"], "Bearer token")
            self.assertEqual(request.kwargs["redirect"], "manual")

    async def test_retry_only_creates_after_not_found(self):
        self.fetch.side_effect = [self.auth, response(404, {}), response(200, {**EVENT, "htmlLink": LINK})]
        self.assertEqual(await self.client.ensure_event(EVENT, retry=True), LINK)
        self.assertEqual(self.fetch.await_count, 3)

    async def test_invalid_lookup_or_timeout_never_posts_blindly(self):
        self.fetch.side_effect = [
            self.auth, TimeoutError("private data"), response(500, {}),
            response(200, {"id": "wrong", "htmlLink": LINK}), response(200, EVENT),
            response(200, {**EVENT, "status": "cancelled"}), response(403, {}),
        ]
        for retryable in [True, True, True, True, False, False]:
            with self.assertRaises(google.CalendarError) as caught:
                await self.client.ensure_event(EVENT, retry=True)
            self.assertEqual(caught.exception.retryable, retryable)
            self.assertNotIn("private data", str(caught.exception))
        self.assertEqual(self.fetch.await_count, 7)
        self.assertTrue(all("body" not in call.kwargs for call in self.fetch.await_args_list[1:]))

    async def test_invalid_credentials_are_not_logged_or_sent_to_calendar(self):
        self.sign.side_effect = ValueError("private key")
        with self.assertRaises(google.CalendarError) as caught:
            await self.client.ensure_event(EVENT, retry=False)
        self.assertFalse(caught.exception.retryable)
        self.assertNotIn("private key", str(caught.exception))
        self.fetch.assert_not_awaited()
        self.sign.side_effect = None
        self.fetch.return_value = response(400, {"error": "private data"})
        with self.assertRaises(google.CalendarError) as caught:
            await self.client.ensure_event(EVENT, retry=False)
        self.assertNotIn("private data", str(caught.exception))
        self.fetch.assert_awaited_once()
