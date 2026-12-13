"""対面活動・イベントの掲載。認証済みの運営 ID は呼び出し側が渡す。"""

import sys
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from schemas import (
    ActivityDetail, ApiError, ErrorDetail, GoogleCalendar, Occurrence, RegisterActivity,
    RegisterEvent, RegisterScheduledActivity,
)

JST = timezone(timedelta(hours=9))
OPERATION = "register_activity"


class RegistrationError(Exception):
    def __init__(self, status_code: int, code: str, message: str, activity_id: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.body = ApiError(error=ErrorDetail(code=code, message=message, activity_id=activity_id))


def _invalid() -> RegistrationError:
    return RegistrationError(422, "validation_error", "入力内容を確認してください。")


def _event_days(event: RegisterEvent) -> list[Occurrence]:
    if event.location and not event.location.venue.strip():
        raise _invalid()
    days = []
    for day in event.occurrences:
        start, end = day.starts_at, day.ends_at
        if start is None and end is None:
            days.append(day)
            continue
        # 日時は秒単位で保存するため、秒未満を含む入力は受け付けない。
        if start is None or end is None or start >= end or start.microsecond or end.microsecond:
            raise _invalid()
        start, end = start.astimezone(JST), end.astimezone(JST)
        if start.date() != day.date or end.date() != day.date:
            raise _invalid()
        days.append(Occurrence(date=day.date, starts_at=start, ends_at=end))
    return days


async def _candidate_day(db, request: RegisterScheduledActivity) -> Occurrence:
    row = await db.prepare("""
        SELECT c.local_date, c.starts_at, c.ends_at, s.status,
               r.candidate_id AS eligible, a.id AS activity_id
        FROM scheduling_candidates c
        JOIN scheduling_cycles s ON s.id = c.cycle_id
        LEFT JOIN scheduling_candidate_results r
          ON (r.cycle_id, r.candidate_id) = (c.cycle_id, c.id)
        LEFT JOIN activities a ON (a.cycle_id, a.candidate_id) = (c.cycle_id, c.id)
        WHERE c.cycle_id = ? AND c.id = ?
    """).bind(request.cycle_id, request.candidate_id).first()
    if not row:
        raise RegistrationError(404, "not_found", "指定されたデータが見つかりません。")
    if row.activity_id:
        raise RegistrationError(
            409, "candidate_already_registered", "この候補日は掲載済みです。", row.activity_id
        )
    if row.status != "aggregated" or not row.eligible:
        raise RegistrationError(409, "candidate_not_ready", "この候補日はまだ掲載できません。")
    return Occurrence(
        date=row.local_date,
        starts_at=datetime.fromisoformat(row.starts_at).astimezone(JST),
        ends_at=datetime.fromisoformat(row.ends_at).astimezone(JST),
    )


async def _replay(db, organizer_id: str, key: str, digest: str) -> ActivityDetail | None:
    row = await db.prepare("""
        SELECT request_hash, response_json FROM api_idempotency_keys
        WHERE organizer_id = ? AND operation = ? AND key = ?
    """).bind(organizer_id, OPERATION, key).first()
    if not row:
        return None
    if row.request_hash != digest:
        raise RegistrationError(
            409, "idempotency_key_reused", "同じキーで異なる内容は登録できません。"
        )
    return ActivityDetail.model_validate_json(row.response_json)


async def _build_detail(db, data: RegisterScheduledActivity | RegisterEvent) -> ActivityDetail:
    if isinstance(data, RegisterScheduledActivity):
        days = [await _candidate_day(db, data)]
    else:
        days = _event_days(data)
    calendar = None
    if any(day.starts_at is not None for day in days):
        calendar = GoogleCalendar(status="pending", event_url=None)
    prefix = "act" if data.kind == "activity" else "evt"
    return ActivityDetail.model_validate({
        "id": f"{prefix}_{uuid4().hex}", "kind": data.kind, "title": data.title,
        "status": "confirmed", "location": data.location, "occurrences": days,
        "description": data.description, "participant_note": data.participant_note,
        "official_event_url": data.official_event_url if isinstance(data, RegisterEvent) else None,
        "google_calendar": calendar,
    })


def _utc(value: datetime | None) -> str | None:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _bind(statement, *values):
    if sys.platform == "emscripten":
        from pyodide.ffi import JsProxy, jsnull

        if isinstance(statement, JsProxy):
            return statement.bind(*(jsnull if value is None else value for value in values))
    return statement.bind(*values)


def _publication(db, request: RegisterActivity, detail: ActivityDetail):
    item = detail.root
    source = request.root if isinstance(request.root, RegisterScheduledActivity) else None
    # 集計状態は書き込み時にも確認する。対象外なら候補IDとの組の CHECK 制約で中断する。
    activity = db.prepare("""
        INSERT INTO activities
            (id, kind, title, status, description, participant_note, location_json,
             official_event_url, cycle_id, candidate_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?,
                (SELECT id FROM scheduling_cycles WHERE id = ? AND status = 'aggregated'), ?)
    """)
    yield _bind(
        activity, item.id, item.kind, item.title, item.status, item.description, item.participant_note,
        item.location.model_dump_json() if item.location else None,
        str(item.official_event_url) if item.official_event_url else None,
        source.cycle_id if source else None, source.candidate_id if source else None,
    )
    for day in item.occurrences:
        occurrence_id = uuid4().hex
        occurrence = db.prepare("""
            INSERT INTO activity_occurrences (id, activity_id, local_date, starts_at, ends_at)
            VALUES (?, ?, ?, ?, ?)
        """)
        yield _bind(occurrence, occurrence_id, item.id, day.date.isoformat(), _utc(day.starts_at), _utc(day.ends_at))
        if day.starts_at is not None:
            yield db.prepare("""
                INSERT INTO calendar_event_syncs (occurrence_id, status, google_event_id, attempt_count)
                VALUES (?, 'pending', ?, 0)
            """).bind(occurrence_id, occurrence_id)
    yield db.prepare("""
        INSERT INTO activity_notification_jobs (activity_id, status, attempt_count)
        VALUES (?, 'pending', 0)
    """).bind(item.id)


async def register_activity(
    db, organizer_id: str, request: RegisterActivity, idempotency_key: str | None = None,
) -> ActivityDetail:
    """掲載成功時は 201 の本文を返す。業務上の失敗は RegistrationError で伝える。"""
    data = request.root
    key = idempotency_key
    if not data.title.strip() or (key is not None and not key.strip()):
        raise _invalid()
    if isinstance(data, RegisterScheduledActivity) and (
        not data.cycle_id.strip() or not data.candidate_id.strip()
    ):
        raise _invalid()

    digest = sha256(request.model_dump_json().encode()).hexdigest() if key else ""
    if key and (saved := await _replay(db, organizer_id, key, digest)):
        return saved

    try:
        detail = await _build_detail(db, data)
        statements = list(_publication(db, request, detail))
        if key:
            statements.append(db.prepare("""
                INSERT INTO api_idempotency_keys
                    (organizer_id, operation, key, request_hash, response_status, response_json)
                VALUES (?, ?, ?, ?, 201, ?)
            """).bind(organizer_id, OPERATION, key, digest, detail.model_dump_json()))
        if sys.platform == "emscripten":
            from pyodide.ffi import JsProxy, to_js

            # Workers SDK のラッパーはリストを変換する。生の D1 バインディングだけ明示変換する。
            if isinstance(db, JsProxy):
                statements = to_js(statements)
        await db.batch(statements)
    except Exception as exc:
        # 別のリクエストが先に確定した場合は、制約エラーの文言に依存せず結果を判定する。
        if key and (saved := await _replay(db, organizer_id, key, digest)):
            return saved
        if isinstance(data, RegisterScheduledActivity) and not isinstance(exc, RegistrationError):
            await _candidate_day(db, data)
        raise
    return detail
