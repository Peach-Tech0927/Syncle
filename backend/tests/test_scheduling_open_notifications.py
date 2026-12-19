"""日程調整の受付開始の Discord 通知（Issue #55）のテスト。

D1 の代わりにマイグレーションを適用した SQLite を使い、Access の署名検証だけを置き換える。
"""

import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from api_app import app
import auth
from discord_client import Posted
from schemas import JST, OpenCycle
from services import scheduling
from services.discord_notifications import dispatch_due_notifications
from services.scheduling_open_notifications import (
    NoticeSettings, answer_url, message_payload, notify_at, opened_notification_statement, settings,
    skip_closed_cycle_notices,
)

BACKEND = Path(__file__).resolve().parents[1]
ORIGIN = "https://circle-battle-team-a.peach-tech.dev"
CYCLE_ID = "sch_202701"
NOTICE_ID = f"scheduling:{CYCLE_ID}:opened"
# 2027年1月の回の回答締切は 2026-12-19 23:59:59 JST。
DEADLINE = datetime(2026, 12, 19, 23, 59, 59, tzinfo=JST)


class Statement:
    def __init__(self, connection, sql, values=()):
        self.connection, self.sql, self.values = connection, sql, values

    def bind(self, *values):
        return Statement(self.connection, self.sql, values)

    def execute(self):
        return self.connection.execute(self.sql, self.values)

    async def first(self):
        with self.connection:
            row = self.execute().fetchone()
        return SimpleNamespace(**row) if row else None

    async def all(self):
        return {"results": [dict(row) for row in self.execute()]}

    async def run(self):
        with self.connection:
            self.execute()


class Database:
    def __init__(self):
        self.connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        for migration in sorted((BACKEND / "migrations").glob("*.sql")):
            self.connection.executescript(migration.read_text(encoding="utf-8"))

    def prepare(self, sql):
        return Statement(self.connection, sql)

    async def batch(self, statements):
        with self.connection:
            for statement in statements:
                statement.execute()


class FakeDiscord:
    def __init__(self):
        self.calls = []

    async def post_message(self, channel_id, payload, nonce):
        self.calls.append((channel_id, payload))
        return Posted(str(1000 + len(self.calls)))

    async def find_message(self, channel_id, ref, since):
        raise AssertionError("照合は呼ばれない想定")


@pytest.fixture
def db():
    database = Database()
    with database.connection as connection:
        connection.execute("INSERT INTO organizers VALUES ('a', 'a@example.com', 1), ('b', 'b@example.com', 1)")
    yield database
    database.connection.close()


@pytest.fixture
def set_now(monkeypatch):
    def set_now(value):
        monkeypatch.setattr(scheduling, "_now", lambda: datetime.fromisoformat(value).astimezone(UTC))

    set_now("2026-12-15T10:00:00+09:00")
    return set_now


def make_client(db, monkeypatch, **variables):
    monkeypatch.setattr(auth, "_verified_email", AsyncMock(return_value="a@example.com"))
    env = SimpleNamespace(DB=db, CF_ACCESS_ISSUER="issuer", CF_ACCESS_AUD="aud", **variables)

    async def with_env(scope, receive, send):
        await app({**scope, "env": env}, receive, send)

    return TestClient(with_env, headers={"Cf-Access-Jwt-Assertion": "assertion"})


@pytest.fixture
def client(db, set_now, monkeypatch):
    return make_client(db, monkeypatch, DISCORD_CHANNEL_ID="channel-1", APP_ORIGIN=f"{ORIGIN}/")


def payload(month="2027-01"):
    return {"kind": "activity", "target_month": month, "candidates": [
        {"starts_at": f"{month}-16T14:00:00+09:00", "ends_at": f"{month}-16T16:00:00+09:00"},
    ]}


def open_cycle(client, key=None):
    return client.post("/api/scheduling", json=payload(), headers={"Idempotency-Key": key} if key else {})


def notifications(db):
    return [dict(row) for row in db.connection.execute("SELECT * FROM discord_notifications ORDER BY id")]


def dispatch(db, discord, now):
    """Cron と同じく、送信対象外の通知を外してから送信する。"""
    skipped = asyncio.run(skip_closed_cycle_notices(db, now))
    return skipped, asyncio.run(dispatch_due_notifications(db, discord, lambda: now))


# 予約


@pytest.mark.parametrize("opened, send_at", [
    ("2026-12-15T00:00:00+09:00", "2026-12-15T03:00:00Z"),
    ("2026-12-15T11:59:59+09:00", "2026-12-15T03:00:00Z"),
    ("2026-12-15T12:00:00+09:00", "2026-12-15T03:00:00Z"),
    ("2026-12-15T12:00:01+09:00", "2026-12-16T03:00:00Z"),
    ("2026-12-15T23:59:59+09:00", "2026-12-16T03:00:00Z"),
])
def test_notify_at_is_noon_of_the_day_or_the_next_day(opened, send_at):
    assert notify_at(datetime.fromisoformat(opened)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") == send_at


def test_open_reserves_one_notification_with_the_link_and_deadline(client, db, set_now):
    set_now("2026-12-15T13:30:00+09:00")
    assert open_cycle(client).status_code == 201

    [row] = notifications(db)
    assert (row["id"], row["channel_id"], row["status"]) == (NOTICE_ID, "channel-1", "pending")
    assert row["send_at"] == row["next_attempt_at"] == "2026-12-16T03:00:00Z"
    assert json.loads(row["payload_json"])["content"].splitlines() == [
        "**日程調整の回答受付が始まりました**",
        "対象: 2027年1月の対面活動",
        "回答締切: 12月19日（土）23:59",
        f"回答はこちら: <{ORIGIN}/adjust?cycle={CYCLE_ID}>",
    ]


def test_replays_and_conflicts_do_not_reserve_again(client, db):
    first = open_cycle(client, key="save")
    assert open_cycle(client, key="save").json() == first.json()
    assert open_cycle(client, key="other").status_code == 409
    assert [row["id"] for row in notifications(db)] == [NOTICE_ID]


def test_open_without_settings_opens_the_cycle_only(db, set_now, monkeypatch):
    client = make_client(db, monkeypatch, DISCORD_CHANNEL_ID="channel-1")
    assert open_cycle(client).status_code == 201
    assert notifications(db) == []
    assert settings(SimpleNamespace(DISCORD_CHANNEL_ID="", APP_ORIGIN=ORIGIN)) is None


def test_failed_registration_reserves_nothing(client, db):
    db.connection.execute("""CREATE TRIGGER fail BEFORE INSERT ON scheduling_cycle_members
                             BEGIN SELECT RAISE(ABORT, 'failed'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="failed"):
        open_cycle(client)
    assert notifications(db) == []


def test_statement_reserves_with_the_cycle_for_automatic_opening(db):
    """自動開始も同じ文を登録の一括処理に加えると、受付開始の時刻から同じ規則で予約される。"""
    cycle = scheduling._build_cycle(OpenCycle.model_validate(payload()), 2)
    opened_at = datetime(2026, 12, 10, 9, 5, tzinfo=JST)
    notice = NoticeSettings("channel-1", ORIGIN)
    statements = scheduling._insert_statements(db, cycle, ["a", "b"])
    asyncio.run(db.batch([*statements, opened_notification_statement(db, notice, cycle, opened_at)]))
    assert opened_notification_statement(db, None, cycle, opened_at) is None

    [row] = notifications(db)
    assert (row["id"], row["send_at"]) == (NOTICE_ID, "2026-12-10T03:00:00Z")
    assert json.loads(row["payload_json"]) == message_payload(cycle, ORIGIN)


def test_answer_url_encodes_the_cycle_id():
    assert answer_url(ORIGIN, "sch_202701") == f"{ORIGIN}/adjust?cycle=sch_202701"
    assert answer_url(ORIGIN, "a&b") == f"{ORIGIN}/adjust?cycle=a%26b"


# 送信


def test_posts_while_collecting_before_the_deadline(client, db):
    open_cycle(client)
    discord = FakeDiscord()
    noon = datetime(2026, 12, 15, 12, 0, tzinfo=JST)
    assert dispatch(db, discord, noon) == (0, {"sent": 1, "retrying": 0, "failed": 0})
    assert discord.calls[0][0] == "channel-1"
    assert f"<{ORIGIN}/adjust?cycle={CYCLE_ID}>" in discord.calls[0][1]["content"]
    assert notifications(db)[0]["status"] == "sent"


def test_skips_after_the_deadline(client, db, set_now):
    # 締切日の12時過ぎに開始した回の通知は翌日12時で、締切を過ぎている。
    set_now("2026-12-19T15:00:00+09:00")
    open_cycle(client)
    discord = FakeDiscord()
    counts = dispatch(db, discord, datetime(2026, 12, 20, 12, 0, tzinfo=JST))
    assert counts == (1, {"sent": 0, "retrying": 0, "failed": 0})
    assert discord.calls == []
    row = notifications(db)[0]
    assert (row["status"], row["next_attempt_at"], row["lease_token"]) == ("failed", None, None)
    assert row["last_error"] == "送信対象外のため投稿しませんでした: 回答締切を過ぎています"


@pytest.mark.parametrize("status", ["processing", "aggregated", "no_match"])
def test_skips_when_the_cycle_is_no_longer_collecting(client, db, status):
    open_cycle(client)
    with db.connection:
        db.connection.execute("UPDATE scheduling_cycles SET status = ?", (status,))
    discord = FakeDiscord()
    assert dispatch(db, discord, datetime(2026, 12, 15, 12, 0, tzinfo=JST))[0] == 1
    assert discord.calls == []
    assert notifications(db)[0]["last_error"].endswith("回答受付が終了しています")


def add_cycle(db, cycle_id=CYCLE_ID, status="collecting"):
    with db.connection:
        db.connection.execute(
            "INSERT INTO scheduling_cycles VALUES (?, ?, 't', ?, ?, ?)",
            (cycle_id, cycle_id[-6:], status, "2026-12-19T14:59:59Z", "2026-12-20T14:59:59Z"),
        )


def reserve(db, notice_id, status="pending", next_attempt_at="2026-12-15T03:00:00Z", lease_token=None):
    with db.connection:
        db.connection.execute(
            "INSERT INTO discord_notifications (id, channel_id, payload_json, send_at, status, attempt_count,"
            " next_attempt_at, lease_token) VALUES (?, 'channel-1', '{\"content\":\"x\"}', ?, ?, 0, ?, ?)",
            (notice_id, next_attempt_at, status, next_attempt_at, lease_token),
        )


def skip(db, now):
    return asyncio.run(skip_closed_cycle_notices(db, now))


def test_deadline_second_is_still_accepted(db):
    add_cycle(db)
    reserve(db, NOTICE_ID)
    assert skip(db, DEADLINE) == 0
    assert skip(db, datetime(2026, 12, 19, 15, 0, tzinfo=UTC)) == 1


def test_only_scheduling_open_notices_are_checked(db):
    reserve(db, "activity:act_1:day_of:2026-12-20")
    reserve(db, "scheduling:sch_209901:opened")
    assert skip(db, DEADLINE) == 1
    rows = {row["id"]: row for row in notifications(db)}
    assert rows["activity:act_1:day_of:2026-12-20"]["status"] == "pending"
    assert rows["scheduling:sch_209901:opened"]["last_error"].endswith("調整回がありません")


def test_sending_notices_are_skipped_only_after_the_lease_expires(db):
    add_cycle(db, status="aggregated")
    reserve(db, NOTICE_ID, "sending", "2026-12-20T03:02:00Z", "lease")
    assert skip(db, datetime(2026, 12, 20, 3, 1, tzinfo=UTC)) == 0
    assert skip(db, datetime(2026, 12, 20, 3, 2, tzinfo=UTC)) == 1
    assert notifications(db)[0]["status"] == "failed"
