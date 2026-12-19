"""日程調整の一覧、受付準備、受付開始。認証済みの運営 ID は呼び出し側が渡す。"""

from calendar import monthrange
import datetime as dt
from hashlib import sha256
import json
from typing import Any

from errors import (
    ANSWERS_CLOSED_BODY, CYCLE_EXISTS_BODY, IDEMPOTENCY_CONFLICT_BODY, ConflictError,
)
from schemas import JST, Candidate, CandidateTimes, Cycle, CycleEnvelope, CycleSetup, OpenCycle, Progress
from services.d1 import run_batch

from services.scheduling_open_notifications import NoticeSettings, opened_notification_statement

OPEN_OPERATION = "open_scheduling_cycle"


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _utc(value: dt.datetime) -> str:
    """D1 に保存する固定桁の UTC 文字列にする。"""
    return value.astimezone(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def cycle_deadlines(target_month: str) -> tuple[dt.datetime, dt.datetime]:
    """回答締切（前月19日）と自動調整期限（前月20日）を日本時間で返す。"""
    previous = dt.date.fromisoformat(f"{target_month}-01") - dt.timedelta(days=1)
    answer = dt.datetime(previous.year, previous.month, 19, 23, 59, 59, tzinfo=JST)
    return answer, answer + dt.timedelta(days=1)


async def _rows(db: Any, sql: str, *values: Any) -> list[Any]:
    statement = db.prepare(sql)
    result = await (statement.bind(*values) if values else statement).all()
    return result["results"]


async def list_cycles(db: Any, month: str) -> dict[str, Any]:
    rows = await _rows(db, "SELECT id, title, status FROM scheduling_cycles WHERE target_month = ?", month)
    return {
        "month": month,
        "cycles": [
            {"id": row["id"], "kind": "activity", "title": row["title"], "status": row["status"]}
            for row in rows
        ],
    }


async def _existing_cycle_id(db: Any, target_month: str) -> str | None:
    rows = await _rows(db, "SELECT id FROM scheduling_cycles WHERE target_month = ?", target_month)
    return rows[0]["id"] if rows else None


async def _eligible_member_ids(db: Any) -> list[str]:
    members = await _rows(db, "SELECT id FROM organizers WHERE access_scheduling = 1 ORDER BY id")
    return [row["id"] for row in members]


async def get_setup(db: Any, target_month: str) -> CycleSetup:
    answer_deadline, decision_deadline = cycle_deadlines(target_month)
    return CycleSetup(
        kind="activity", target_month=target_month, time_zone="Asia/Tokyo",
        answer_deadline_at=answer_deadline, decision_deadline_at=decision_deadline,
        existing_cycle_id=await _existing_cycle_id(db, target_month),
    )


async def _replay(db: Any, organizer_id: str, key: str, digest: str) -> CycleEnvelope | None:
    """同じキーで受付を開始済みなら保存した応答を返す。内容が異なれば競合とする。"""
    rows = await _rows(db, """
        SELECT request_hash, response_json FROM api_idempotency_keys
        WHERE organizer_id = ? AND operation = ? AND "key" = ?
    """, organizer_id, OPEN_OPERATION, key)
    if not rows:
        return None
    if rows[0]["request_hash"] != digest:
        raise ConflictError(IDEMPOTENCY_CONFLICT_BODY)
    return CycleEnvelope.model_validate_json(rows[0]["response_json"])


async def _saved_or_cycle_exists(db: Any, organizer_id: str, key: str | None, digest: str) -> CycleEnvelope:
    """同じ月の調整回が登録済みのときに呼ぶ。

    最初の再送確認の後で、同じキーと内容の先行リクエストが登録した場合は、その応答を返す。
    それ以外は 409 とする。
    """
    if key and (saved := await _replay(db, organizer_id, key, digest)):
        return saved
    raise ConflictError(CYCLE_EXISTS_BODY)


def _build_cycle(data: OpenCycle, member_count: int) -> Cycle:
    year, month = data.target_month.split("-")
    answer_deadline, decision_deadline = cycle_deadlines(data.target_month)
    return Cycle(
        # 調整回は月に1件、候補は1日1枠なので、対象月と日付から一意な ID になる。
        id=f"sch_{year}{month}", kind="activity", title=f"{int(year)}年{int(month)}月の対面活動",
        status="collecting", target_month=data.target_month,
        answer_deadline_at=answer_deadline, decision_deadline_at=decision_deadline,
        candidates=[
            Candidate(id=f"cand_{item.starts_at:%d}", starts_at=item.starts_at, ends_at=item.ends_at,
                      location=None)
            for item in data.candidates
        ],
        progress=Progress(submitted=0, total=member_count), my_response=None, result=None,
    )


def _insert_statements(db: Any, cycle: Cycle, member_ids: list[str]) -> list[Any]:
    # 候補日と回答対象者は JSON で渡し、件数によらず1文ずつで登録する。
    candidates = [
        {"id": item.id, "local_date": item.starts_at.date().isoformat(),
         "starts_at": _utc(item.starts_at), "ends_at": _utc(item.ends_at)}
        for item in cycle.candidates
    ]
    return [
        db.prepare("""
            INSERT INTO scheduling_cycles
                (id, target_month, title, status, answer_deadline_at, decision_deadline_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """).bind(cycle.id, cycle.target_month, cycle.title, cycle.status,
                  _utc(cycle.answer_deadline_at), _utc(cycle.decision_deadline_at)),
        db.prepare("""
            INSERT INTO scheduling_candidates (cycle_id, id, local_date, starts_at, ends_at)
            SELECT ?, json_extract(value, '$.id'), json_extract(value, '$.local_date'),
                   json_extract(value, '$.starts_at'), json_extract(value, '$.ends_at')
            FROM json_each(?)
        """).bind(cycle.id, json.dumps(candidates)),
        db.prepare("""
            INSERT INTO scheduling_cycle_members (cycle_id, organizer_id)
            SELECT ?, value FROM json_each(?)
        """).bind(cycle.id, json.dumps(member_ids)),
    ]


async def open_cycle(
    db: Any, organizer_id: str, data: OpenCycle, idempotency_key: str | None = None,
    notice: NoticeSettings | None = None,
) -> CycleEnvelope:
    """調整回、候補日時、回答対象者を一括登録する。登録できない場合は ConflictError を送出する。

    notice を渡すと、受付開始の Discord 通知も同じ一括処理で予約する。
    """
    # 候補の順序や時差の表記だけが異なる再送は、同じ内容として扱う。
    digest = sha256(data.model_dump_json().encode()).hexdigest()
    if idempotency_key and (saved := await _replay(db, organizer_id, idempotency_key, digest)):
        return saved
    if await _existing_cycle_id(db, data.target_month):
        return await _saved_or_cycle_exists(db, organizer_id, idempotency_key, digest)
    # 締切の 23:59:59 は、その1秒間が終わるまで受付中とする。
    if _now().replace(microsecond=0) > cycle_deadlines(data.target_month)[0]:
        raise ConflictError(ANSWERS_CLOSED_BODY)

    # 回答対象者は、受付開始時点で日程調整の権限を持つ運営メンバー全員。
    member_ids = await _eligible_member_ids(db)
    envelope = CycleEnvelope(cycle=_build_cycle(data, len(member_ids)))
    statements = _insert_statements(db, envelope.cycle, member_ids)
    if idempotency_key:
        statements.append(db.prepare("""
            INSERT INTO api_idempotency_keys
                (organizer_id, operation, "key", request_hash, response_status, response_json)
            VALUES (?, ?, ?, ?, 201, ?)
        """).bind(organizer_id, OPEN_OPERATION, idempotency_key, digest, envelope.model_dump_json()))
    # 登録と同じ一括処理で予約するため、受付開始が確定した回にだけ通知が1件残る。
    if notification := opened_notification_statement(db, notice, envelope.cycle, _now()):
        statements.append(notification)
    try:
        await run_batch(db, statements)
    except Exception:
        # 同時に届いた別のリクエストが先に登録した場合は、保存済みの内容から応答を決める。
        if await _existing_cycle_id(db, data.target_month):
            return await _saved_or_cycle_exists(db, organizer_id, idempotency_key, digest)
        if idempotency_key and (saved := await _replay(db, organizer_id, idempotency_key, digest)):
            return saved
        raise
    return envelope


def _automatic_candidates(first_day: dt.date, excluded_dates: str) -> list[CandidateTimes]:
    try:
        values = excluded_dates.strip().split(",") if excluded_dates.strip() else []
        excluded = {value.strip() for value in values}
        if any(dt.date.fromisoformat(value).isoformat() != value for value in excluded):
            raise ValueError
    except (AttributeError, ValueError):
        raise ValueError("SCHEDULING_EXCLUDED_DATES には YYYY-MM-DD 形式の日付をカンマ区切りで指定してください") from None

    _, days = monthrange(first_day.year, first_day.month)
    dates = (first_day.replace(day=day) for day in range(1, days + 1))
    return [
        CandidateTimes(starts_at=dt.datetime.combine(day, dt.time(17), JST),
                       ends_at=dt.datetime.combine(day, dt.time(20), JST))
        for day in dates if day.weekday() < 5 and day.isoformat() not in excluded
    ]


async def open_next_month(db: Any, scheduled_at: dt.datetime, excluded_dates: str) -> None:
    """毎月10日09:05から回答締切まで、翌月の受付が未作成なら開始する。"""
    local = scheduled_at.astimezone(JST).replace(microsecond=0)
    first_day = dt.date(local.year + (local.month == 12), local.month % 12 + 1, 1)
    target_month = first_day.isoformat()[:7]
    opens_at = local.replace(day=10, hour=9, minute=5, second=0)
    deadline, _ = cycle_deadlines(target_month)
    if not opens_at <= local <= deadline or await _existing_cycle_id(db, target_month):
        return

    candidates = _automatic_candidates(first_day, excluded_dates)
    if not candidates:
        print(f"scheduling: {target_month} の自動受付を見送りました（候補日が0件）")
        return
    member_ids = await _eligible_member_ids(db)
    if not member_ids:
        print(f"scheduling: {target_month} の自動受付を見送りました（回答対象者が0人）")
        return

    data = OpenCycle(kind="activity", target_month=target_month, candidates=candidates)
    cycle = _build_cycle(data, len(member_ids))
    # 配信が遅れたイベントも、実行時点で締切済みなら書き込まない。
    if _now().replace(microsecond=0) > deadline:
        return
    try:
        await run_batch(db, _insert_statements(db, cycle, member_ids))
    except Exception:
        # 手動開始や別の Cron が先に作成した回をそのまま使う。
        if not await _existing_cycle_id(db, target_month):
            raise
