"""GET /api/activities と GET /api/activities/{activity_id} のテスト。

main.py は Workers 専用の `workers` モジュールをimportするため、テストでは使わず、
events_get のルーターだけを載せた小さなFastAPIアプリで確認する。
D1 の代わりに、同じマイグレーションを適用した SQLite を使う。
"""

import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

import events_get
from errors import handle_validation_error

BACKEND = Path(__file__).resolve().parents[1]


class FakeD1:
    """D1 の prepare().bind().all() だけを SQLite で再現する。"""

    def __init__(self):
        self.connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        for migration in sorted((BACKEND / "migrations").glob("*.sql")):
            self.connection.executescript(migration.read_text(encoding="utf-8"))
        self.connection.executescript((BACKEND / "tests/seed.sql").read_text(encoding="utf-8"))

    def prepare(self, sql):
        return FakeStatement(self.connection, sql)


class FakeStatement:
    def __init__(self, connection, sql, values=()):
        self.connection, self.sql, self.values = connection, sql, values

    def bind(self, *values):
        return FakeStatement(self.connection, self.sql, values)

    async def all(self):
        return {"results": [dict(row) for row in self.connection.execute(self.sql, self.values)]}


class FakeEnv:
    def __init__(self):
        self.DB = FakeD1()


@pytest.fixture
def client():
    app = FastAPI()
    env = FakeEnv()

    @app.middleware("http")
    async def add_env(request, call_next):
        # 本番では Workers が scope["env"] を入れる。
        request.scope["env"] = env
        return await call_next(request)

    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.include_router(events_get.router)
    test_client = TestClient(app)
    test_client.db = env.DB.connection
    yield test_client
    env.DB.connection.close()


def get_month(client, month):
    response = client.get("/api/activities", params={"month": month})
    assert response.status_code == 200
    return response.json()


def test_empty_month_returns_200_with_empty_lists(client):
    assert get_month(client, "2027-06") == {
        "month": "2027-06", "time_zone": "Asia/Tokyo", "items": [], "notes": [],
    }


def test_returns_activities_and_notes_of_the_month_in_japan_time(client):
    """開催日順に返し、日時は日本時間に直す。前後の月の開催日と注記は含めない。"""
    assert get_month(client, "2027-02") == {
        "month": "2027-02",
        "time_zone": "Asia/Tokyo",
        "items": [
            {
                "id": "act_no_room", "kind": "activity", "title": "教室未定の対面活動",
                "status": "completed", "location": None,
                "occurrences": [{
                    "date": "2027-02-01",
                    "starts_at": "2027-02-01T00:30:00+09:00",
                    "ends_at": "2027-02-01T02:00:00+09:00",
                }],
            },
            {
                "id": "act_classroom", "kind": "activity", "title": "対面活動",
                "status": "confirmed", "location": {"venue": "9", "room": "405"},
                "occurrences": [{
                    "date": "2027-02-20",
                    "starts_at": "2027-02-20T17:00:00+09:00",
                    "ends_at": "2027-02-20T20:00:00+09:00",
                }],
            },
            {
                "id": "evt_multi_day", "kind": "event", "title": "地域交流フェスティバル",
                "status": "confirmed",
                "location": {"type": "external_venue", "venue": "市民交流センター"},
                "occurrences": [{
                    "date": "2027-02-28",
                    "starts_at": "2027-02-28T14:00:00+09:00",
                    "ends_at": "2027-02-28T16:00:00+09:00",
                }],
            },
        ],
        "notes": [{"date": "2027-02-08", "label": "活動準備日"}],
    }


def test_school_events_are_returned_as_notes_with_category(client):
    """学校関係の予定は category と祝日名付きの注記として、同じ日の注記・活動と並べて返す。"""
    client.db.executescript("""
        INSERT INTO school_events (local_date, event_type, title, description, academic_year, source)
        VALUES ('2027-02-08', 'holiday_class', '祝日授業日', '建国記念の日', 2026, 'seikei_calendar'),
               ('2027-03-01', 'holiday_class', '祝日授業日', '翌月', 2026, 'seikei_calendar');
    """)
    body = get_month(client, "2027-02")
    assert body["notes"] == [
        {"date": "2027-02-08", "label": "活動準備日"},
        {"date": "2027-02-08", "label": "祝日授業日", "category": "school", "description": "建国記念の日"},
    ]
    assert [item["id"] for item in body["items"]] == ["act_no_room", "act_classroom", "evt_multi_day"]


def test_event_crossing_months_and_undecided_time(client):
    body = get_month(client, "2027-03")
    assert [item["id"] for item in body["items"]] == ["evt_multi_day"]
    assert body["items"][0]["occurrences"] == [
        {"date": "2027-03-01", "starts_at": None, "ends_at": None},
    ]
    assert body["notes"] == [{"date": "2027-03-31", "label": "年度末"}]


def test_multiple_occurrences_in_a_month_are_grouped(client):
    client.db.execute(
        "INSERT INTO activity_occurrences (id, activity_id, local_date) "
        "VALUES ('occ_multi_day_0', 'evt_multi_day', '2027-02-10')"
    )
    items = get_month(client, "2027-02")["items"]
    assert [item["id"] for item in items] == ["act_no_room", "evt_multi_day", "act_classroom"]
    assert [o["date"] for o in items[1]["occurrences"]] == ["2027-02-10", "2027-02-28"]


def test_candidate_location_type_is_not_returned_for_activity():
    location = events_get.store._location("activity", '{"type":"classroom","venue":"9","room":"405"}')
    assert location == {"venue": "9", "room": "405"}


@pytest.mark.parametrize("month", ["0001-01", "0010-01", "0100-01", "1000-12", "9999-12"])
def test_boundary_years_are_accepted(client, month):
    assert get_month(client, month)["items"] == []


@pytest.mark.parametrize("params", [
    {},
    *({"month": month} for month in (
        "", "0000-01", "２０２６-12", "2027-13", "2027-1", "2027-00", "2027-01\n", "2027-01-01", "not-a-month",
    )),
])
def test_missing_or_invalid_month_returns_422(client, params):
    response = client.get("/api/activities", params=params)
    assert response.status_code == 422
    assert response.json() == {
        "error": {"code": "validation_error", "message": "入力内容を確認してください。"},
    }


def test_openapi_matches_actual_responses(client):
    operation = client.get("/openapi.json").json()["paths"]["/api/activities"]["get"]
    assert [(p["name"], p["required"]) for p in operation["parameters"]] == [("month", True)]
    schemas = {
        status: response["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]
        for status, response in operation["responses"].items()
    }
    assert schemas == {"200": "ActivityList", "422": "ApiError"}


def get_detail(client, activity_id):
    response = client.get(f"/api/activities/{activity_id}")
    assert response.status_code == 200
    return response.json()


def test_detail_returns_all_occurrences_and_guidance(client):
    """月をまたぐ予定でも全開催日を返し、カレンダーのリンクは最初の開催日のものにする。"""
    assert get_detail(client, "evt_multi_day") == {
        "id": "evt_multi_day", "kind": "event", "title": "地域交流フェスティバル", "status": "confirmed",
        "location": {"type": "external_venue", "venue": "市民交流センター"},
        "occurrences": [
            {
                "date": "2027-02-28",
                "starts_at": "2027-02-28T14:00:00+09:00",
                "ends_at": "2027-02-28T16:00:00+09:00",
            },
            {"date": "2027-03-01", "starts_at": None, "ends_at": None},
        ],
        "description": "地域の団体と交流するイベントに参加します。",
        "participant_note": "会場の正面入口に集合してください。",
        "official_event_url": "https://example.com/events/exchange-festival",
        "google_calendar": {
            "status": "registered", "event_url": "https://calendar.google.com/calendar/event?eid=day1",
        },
    }


def test_detail_location_matches_list(client):
    for item in get_month(client, "2027-02")["items"]:
        assert get_detail(client, item["id"])["location"] == item["location"]


def test_detail_without_optional_values(client):
    body = get_detail(client, "act_no_room")
    for key in ("location", "description", "participant_note", "official_event_url", "google_calendar"):
        assert body[key] is None


@pytest.mark.parametrize("change, expected", [
    ("UPDATE calendar_event_syncs SET status = 'pending' WHERE occurrence_id = 'occ_multi_day_2'", "pending"),
    ("DELETE FROM calendar_event_syncs WHERE occurrence_id = 'occ_multi_day_2'", "pending"),
    ("UPDATE calendar_event_syncs SET status = 'failed' WHERE occurrence_id = 'occ_multi_day_2'", "failed"),
])
def test_calendar_is_registered_only_when_all_occurrences_are(client, change, expected):
    client.db.execute(change)
    assert get_detail(client, "evt_multi_day")["google_calendar"] == {"status": expected, "event_url": None}


def test_activity_without_occurrences(client):
    client.db.execute(
        "INSERT INTO activities (id, kind, title, status) VALUES ('evt_no_date', 'event', '日程未定', 'confirmed')"
    )
    body = get_detail(client, "evt_no_date")
    assert body["occurrences"] == []
    assert body["google_calendar"] is None


def test_unknown_activity_returns_404(client):
    response = client.get("/api/activities/missing")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "指定されたデータが見つかりません。"},
    }
