"""日程調整の一覧、受付準備、受付開始のテスト。

D1 の代わりにマイグレーションを適用した SQLite を使い、Access の署名検証だけを置き換える。
"""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient
import pytest

from api_app import app
import auth
from errors import ConflictError
from schemas import OpenCycle
from services import scheduling

BACKEND = Path(__file__).resolve().parents[1]
PATH = "/api/scheduling"
VALIDATION_ERROR = {"error": {"code": "validation_error", "message": "入力内容を確認してください。"}}


class Statement:
    def __init__(self, connection, sql, values=()):
        self.connection, self.sql, self.values = connection, sql, values

    def bind(self, *values):
        return Statement(self.connection, self.sql, values)

    def execute(self):
        return self.connection.execute(self.sql, self.values)

    async def first(self):
        row = self.execute().fetchone()
        return SimpleNamespace(**row) if row else None

    async def all(self):
        return {"results": [dict(row) for row in self.execute()]}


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
        await asyncio.sleep(0)  # 競合する呼び出しが、どちらも書き込み前の確認を終えてから書き込む。
        with self.connection:
            for statement in statements:
                statement.execute()


@pytest.fixture
def db():
    database = Database()
    with database.connection as connection:
        connection.execute("""INSERT INTO organizers VALUES
            ('a', 'a@example.com', 1), ('b', 'b@example.com', 1), ('c', 'c@example.com', 0)""")
    yield database
    database.connection.close()


@pytest.fixture
def set_now(monkeypatch):
    def set_now(value):
        monkeypatch.setattr(scheduling, "_now", lambda: datetime.fromisoformat(value).astimezone(UTC))

    set_now("2026-12-15T12:00:00+09:00")
    return set_now


@pytest.fixture
def client(db, set_now, monkeypatch):
    monkeypatch.setattr(auth, "_verified_email", AsyncMock(return_value="a@example.com"))
    env = SimpleNamespace(DB=db, CF_ACCESS_ISSUER="issuer", CF_ACCESS_AUD="aud")

    async def with_env(scope, receive, send):
        await app({**scope, "env": env}, receive, send)  # 本番では Workers が env を入れる。

    return TestClient(with_env, headers={"Cf-Access-Jwt-Assertion": "assertion"})


def times(day, start="14:00:00", end="16:00:00", month="2027-01", offset="+09:00"):
    return {"starts_at": f"{month}-{day}T{start}{offset}", "ends_at": f"{month}-{day}T{end}{offset}"}


def payload(*candidates, month="2027-01"):
    return {"kind": "activity", "target_month": month,
            "candidates": list(candidates) or [times("16"), times("23")]}


def open_cycle(client, data=None, key=None):
    return client.post(PATH, json=data or payload(), headers={"Idempotency-Key": key} if key else {})


def rows(db, table):
    return [dict(row) for row in db.connection.execute(f"SELECT * FROM {table}")]


def assert_conflict(response, code):
    assert (response.status_code, response.json()["error"]["code"]) == (409, code)


def assert_nothing_saved(db):
    for table in ("scheduling_cycles", "scheduling_candidates", "scheduling_cycle_members", "api_idempotency_keys"):
        assert rows(db, table) == []


# GET /api/scheduling


def test_list_is_empty_without_a_cycle(client):
    response = client.get(PATH, params={"month": "2027-01"})
    assert (response.status_code, response.json()) == (200, {"month": "2027-01", "cycles": []})


@pytest.mark.parametrize("status", ["collecting", "processing", "aggregated", "no_match"])
def test_list_returns_only_the_cycle_of_the_month(client, db, status):
    db.connection.execute("""INSERT INTO scheduling_cycles VALUES
        ('jan', '2027-01', '1月', ?, '2026-12-19T14:59:59Z', '2026-12-20T14:59:59Z'),
        ('feb', '2027-02', '2月', 'collecting', '2027-01-19T14:59:59Z', '2027-01-20T14:59:59Z')""", (status,))
    assert client.get(PATH, params={"month": "2027-01"}).json() == {
        "month": "2027-01",
        "cycles": [{"id": "jan", "kind": "activity", "title": "1月", "status": status}],
    }


@pytest.mark.parametrize("params", [{}, {"month": ""}, {"month": "2027-13"}, {"month": "2027-1"}])
def test_list_rejects_invalid_month(client, params):
    response = client.get(PATH, params=params)
    assert (response.status_code, response.json()) == (422, VALIDATION_ERROR)


# GET /api/scheduling/setup


@pytest.mark.parametrize("month, previous", [
    ("2027-01", "2026-12"), ("2027-03", "2027-02"), ("0001-02", "0001-01"), ("9999-12", "9999-11"),
])
def test_setup_returns_deadlines_in_the_previous_month(client, month, previous):
    response = client.get(f"{PATH}/setup", params={"kind": "activity", "target_month": month})
    assert (response.status_code, response.json()) == (200, {
        "kind": "activity", "target_month": month, "time_zone": "Asia/Tokyo",
        "answer_deadline_at": f"{previous}-19T23:59:59+09:00",
        "decision_deadline_at": f"{previous}-20T23:59:59+09:00",
        "existing_cycle_id": None,
    })


def test_setup_returns_the_opened_cycle(client):
    cycle = open_cycle(client).json()["cycle"]
    for month, expected in (("2027-01", cycle["id"]), ("2027-02", None)):
        body = client.get(f"{PATH}/setup", params={"kind": "activity", "target_month": month}).json()
        assert body["existing_cycle_id"] == expected


@pytest.mark.parametrize("params", [
    {"target_month": "2027-01"}, {"kind": "activity"},
    {"kind": "event", "target_month": "2027-01"}, {"kind": "activity", "target_month": "2027-00"},
    {"kind": "activity", "target_month": "0001-01"},
])
def test_setup_rejects_invalid_input(client, params):
    response = client.get(f"{PATH}/setup", params=params)
    assert (response.status_code, response.json()) == (422, VALIDATION_ERROR)


# POST /api/scheduling


def test_open_returns_and_saves_the_cycle(client, db):
    # 候補は開始順に並べ、時差は日本時間に揃える。
    response = open_cycle(client, payload(times("23"), times("15", "15:00:00", "16:30:00", offset="Z")))
    assert response.status_code == 201
    assert response.json() == {"cycle": {
        "id": "sch_202701", "kind": "activity", "title": "2027年1月の対面活動", "status": "collecting",
        "target_month": "2027-01",
        "answer_deadline_at": "2026-12-19T23:59:59+09:00",
        "decision_deadline_at": "2026-12-20T23:59:59+09:00",
        "candidates": [
            {"id": "cand_16", "location": None,
             "starts_at": "2027-01-16T00:00:00+09:00", "ends_at": "2027-01-16T01:30:00+09:00"},
            {"id": "cand_23", "location": None,
             "starts_at": "2027-01-23T14:00:00+09:00", "ends_at": "2027-01-23T16:00:00+09:00"},
        ],
        "progress": {"submitted": 0, "total": 2}, "my_response": None, "result": None,
    }}
    assert rows(db, "scheduling_cycles") == [{
        "id": "sch_202701", "target_month": "2027-01", "title": "2027年1月の対面活動", "status": "collecting",
        "answer_deadline_at": "2026-12-19T14:59:59Z", "decision_deadline_at": "2026-12-20T14:59:59Z",
    }]
    assert rows(db, "scheduling_candidates") == [
        {"cycle_id": "sch_202701", "id": "cand_16", "local_date": "2027-01-16",
         "starts_at": "2027-01-15T15:00:00Z", "ends_at": "2027-01-15T16:30:00Z", "location_json": None},
        {"cycle_id": "sch_202701", "id": "cand_23", "local_date": "2027-01-23",
         "starts_at": "2027-01-23T05:00:00Z", "ends_at": "2027-01-23T07:00:00Z", "location_json": None},
    ]
    # 日程調整の権限を持たない運営メンバー c は回答対象にしない。
    assert [row["organizer_id"] for row in rows(db, "scheduling_cycle_members")] == ["a", "b"]
    assert rows(db, "api_idempotency_keys") == []


@pytest.mark.parametrize("data", [
    {**payload(), "candidates": []},
    {**payload(), "kind": "event"},
    payload(month="2027-13"),
    payload(month="0001-01"),
    payload(times("16"), times("01", month="2027-02")),
    payload(times("31", "15:00:00", "16:00:00", offset="Z")),  # 日本時間では2月1日
    payload(times("16"), times("16", "18:00:00", "19:00:00")),
    payload(times("16", "16:00:00", "14:00:00")),
    payload(times("16", "14:00:00", "14:00:00")),
    payload({"starts_at": "2027-01-16T23:00:00+09:00", "ends_at": "2027-01-17T01:00:00+09:00"}),
    payload(times("16", offset="")),
    payload(times("16", "14:00:00.5")),
    payload(times("16", "14:00:00.0000001")),
    payload({"starts_at": "2027-01-16T14:00:00+09:00"}),
    payload(times("31", "23:00:00", "23:30:00", month="9999-12", offset="Z"), month="9999-12"),
])
def test_open_rejects_invalid_input(client, db, data):
    response = open_cycle(client, data)
    assert (response.status_code, response.json()) == (422, VALIDATION_ERROR)
    assert_nothing_saved(db)


def test_open_rejects_a_blank_idempotency_key(client, db):
    for key in ("", " "):
        assert client.post(PATH, json=payload(), headers={"Idempotency-Key": key}).status_code == 422
    assert_nothing_saved(db)


def test_open_conflicts_with_the_cycle_of_the_same_month(client, db):
    assert open_cycle(client).status_code == 201
    assert_conflict(open_cycle(client, key="new"), "cycle_already_exists")
    assert len(rows(db, "scheduling_cycles")) == 1


def test_open_is_accepted_until_the_answer_deadline(client, db, set_now):
    set_now("2026-12-20T00:00:00+09:00")
    assert_conflict(open_cycle(client, key="late"), "answers_closed")
    assert_nothing_saved(db)
    set_now("2026-12-19T23:59:59.999+09:00")
    assert open_cycle(client).status_code == 201


def test_replay_returns_the_saved_response(client, db, set_now):
    first = open_cycle(client, key="save")
    # 締切後や状態の変更後でも、最初の応答を返す。候補の順序と時差の表記は問わない。
    set_now("2027-01-01T00:00:00+09:00")
    db.connection.execute("UPDATE scheduling_cycles SET status = 'processing'")
    replay = open_cycle(client, payload(times("23"), times("16", "05:00:00", "07:00:00", offset="Z")), "save")
    assert (replay.status_code, replay.json()) == (201, first.json())
    assert len(rows(db, "scheduling_cycles")) == len(rows(db, "api_idempotency_keys")) == 1


def test_reused_key_with_different_content_conflicts(client, db):
    open_cycle(client, key="save")
    assert_conflict(open_cycle(client, payload(times("16")), "save"), "idempotency_key_reused")
    other_month = payload(times("16", month="2027-02"), month="2027-02")
    assert_conflict(open_cycle(client, other_month, "save"), "idempotency_key_reused")
    assert len(rows(db, "scheduling_cycles")) == 1


def race(db, *requests):
    async def run():
        return await asyncio.gather(*(
            scheduling.open_cycle(db, "a", OpenCycle.model_validate(data), key) for data, key in requests
        ), return_exceptions=True)

    return asyncio.run(run())


def test_concurrent_replays_open_one_cycle(db, set_now):
    first, second = race(db, (payload(), "save"), (payload(), "save"))
    assert first == second
    assert len(rows(db, "scheduling_cycles")) == 1


def test_replay_committed_after_the_first_check(db, set_now, monkeypatch):
    """最初の再送確認と登録済みの確認の間に、同じキーと内容の先行リクエストがコミットした場合。"""
    replay = scheduling._replay
    data = OpenCycle.model_validate(payload())
    leading = []

    async def commit_between_checks(*args):
        saved = await replay(*args)
        if not leading:
            monkeypatch.setattr(scheduling, "_replay", replay)
            leading.append(await scheduling.open_cycle(db, "a", data, "save"))
            monkeypatch.setattr(scheduling, "_replay", commit_between_checks)
        return saved

    monkeypatch.setattr(scheduling, "_replay", commit_between_checks)
    retried = asyncio.run(scheduling.open_cycle(db, "a", data, "save"))
    assert retried == leading[0]
    assert len(rows(db, "scheduling_cycles")) == len(rows(db, "api_idempotency_keys")) == 1


@pytest.mark.parametrize("key, code", [("save", "idempotency_key_reused"), (None, "cycle_already_exists")])
def test_concurrent_requests_conflict(db, set_now, key, code):
    _, second = race(db, (payload(), key), (payload(times("17")), key))
    assert isinstance(second, ConflictError)
    assert second.body["error"]["code"] == code
    assert [row["id"] for row in rows(db, "scheduling_candidates")] == ["cand_16", "cand_23"]


def test_failed_registration_saves_nothing(client, db):
    db.connection.execute("""CREATE TRIGGER fail BEFORE INSERT ON api_idempotency_keys
                             BEGIN SELECT RAISE(ABORT, 'failed'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="failed"):
        open_cycle(client, key="save")
    assert_nothing_saved(db)


# 認証と OpenAPI

REQUESTS = [
    ("GET", f"{PATH}?month=2027-01", None),
    ("GET", f"{PATH}/setup?kind=activity&target_month=2027-01", None),
    ("POST", PATH, payload()),
]


@pytest.mark.parametrize("method, url, data", REQUESTS)
def test_access_is_required(client, db, method, url, data):
    db.connection.execute("UPDATE organizers SET access_scheduling = 0")
    assert client.request(method, url, json=data).status_code == 403
    del client.headers["Cf-Access-Jwt-Assertion"]
    assert client.request(method, url, json=data).status_code == 401
    assert_nothing_saved(db)


def test_openapi_documents_implemented_operations():
    paths = app.openapi()["paths"]
    for path, method, statuses in (
        (PATH, "get", {"200", "401", "403", "422"}),
        (f"{PATH}/setup", "get", {"200", "401", "403", "422"}),
        (PATH, "post", {"201", "401", "403", "409", "422"}),
    ):
        operation = paths[path][method]
        assert "x-implementation-status" not in operation
        assert operation["security"] == [{"CloudflareAccess": []}]
        assert set(operation["responses"]) == statuses
