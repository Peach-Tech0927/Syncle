"""D1 からのデータ取得。"""

import datetime as dt
import json
from typing import Any

from schemas import JST

# activities には掲載済みの予定だけが保存される。local_date は日本時間の YYYY-MM-DD。
MONTH_ACTIVITIES_SQL = """
SELECT a.id, a.kind, a.title, a.status, a.location_json,
       o.local_date, o.starts_at, o.ends_at
FROM activity_occurrences AS o
JOIN activities AS a ON a.id = o.activity_id
WHERE o.local_date BETWEEN ? AND ?
ORDER BY o.local_date, o.starts_at, a.id, o.id
"""
# 学校関係の予定（school_events）は category = 'school' の注記として合流させる。
MONTH_NOTES_SQL = """
SELECT local_date, label, NULL AS category, NULL AS description
FROM calendar_notes
WHERE local_date BETWEEN ? AND ?
UNION ALL
SELECT local_date, title AS label, 'school' AS category, description
FROM school_events
WHERE local_date BETWEEN ? AND ?
ORDER BY local_date, label
"""
ACTIVITY_DETAIL_SQL = """
SELECT a.id, a.kind, a.title, a.status, a.location_json,
       a.description, a.participant_note, a.official_event_url,
       o.local_date, o.starts_at, o.ends_at,
       s.status AS sync_status, s.event_url AS sync_event_url
FROM activities AS a
LEFT JOIN activity_occurrences AS o ON o.activity_id = a.id
LEFT JOIN calendar_event_syncs AS s ON s.occurrence_id = o.id
WHERE a.id = ?
ORDER BY o.local_date, o.starts_at, o.id
"""


def _to_jst(value: str | None) -> dt.datetime | None:
    """UTC で保存された日時を日本時間に変換する。"""
    if value is None:
        return None
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed.astimezone(JST)


def _location(kind: str, location_json: str | None) -> dict[str, Any] | None:
    location = json.loads(location_json) if location_json else None
    if location is not None and kind == "activity":
        # 候補日の会場が持つ type は、対面活動の応答には含めない。
        return {"venue": location["venue"], "room": location["room"]}
    return location


def _summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"],
        "status": row["status"],
        "location": _location(row["kind"], row["location_json"]),
        "occurrences": [],
    }


def _occurrence(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "date": row["local_date"],
        "starts_at": _to_jst(row["starts_at"]),
        "ends_at": _to_jst(row["ends_at"]),
    }


def _google_calendar(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """開催日ごとの登録状況（開催日順）を、予定1件の連携状況にまとめる。"""
    statuses = [row["sync_status"] for row in rows]
    if not any(statuses):
        return None  # 連携の対象外
    if all(status == "registered" for status in statuses):
        return {"status": "registered", "event_url": rows[0]["sync_event_url"]}
    return {"status": "failed" if "failed" in statuses else "pending", "event_url": None}


async def get_activity(env: Any, activity_id: str) -> dict[str, Any] | None:
    """予定の詳細を全開催日とともに返す。予定がなければ None を返す。"""
    result = await env.DB.prepare(ACTIVITY_DETAIL_SQL).bind(activity_id).all()
    rows = result["results"]
    if not rows:
        return None
    return {
        **_summary(rows[0]),
        # 開催日がない予定は、LEFT JOIN により local_date が NULL の1行になる。
        "occurrences": [_occurrence(row) for row in rows if row["local_date"] is not None],
        "description": rows[0]["description"],
        "participant_note": rows[0]["participant_note"],
        "official_event_url": rows[0]["official_event_url"],
        "google_calendar": _google_calendar(rows),
    }


async def list_month_activities(env: Any, month: str) -> dict[str, Any]:
    """検証済みの month（YYYY-MM）に開催日がある予定と、その月の注記を返す。

    複数日の予定は1件にまとめ、occurrences には対象月の開催日だけを含める。
    """
    # YYYY-MM-DD の文字列比較なので、31日がない月でも月末まで正しく絞り込める。
    date_range = (f"{month}-01", f"{month}-31")
    activities = await env.DB.prepare(MONTH_ACTIVITIES_SQL).bind(*date_range).all()
    notes = await env.DB.prepare(MONTH_NOTES_SQL).bind(*date_range, *date_range).all()

    items: dict[str, dict[str, Any]] = {}
    for row in activities["results"]:
        item = items.setdefault(row["id"], _summary(row))
        item["occurrences"].append(_occurrence(row))

    return {
        "month": month,
        "time_zone": "Asia/Tokyo",
        "items": list(items.values()),
        "notes": [_note(row) for row in notes["results"]],
    }


def _note(row: dict[str, Any]) -> dict[str, Any]:
    # 既存の注記は date と label だけを返し、学校関係の予定にだけ category と description を付ける。
    note = {"date": row["local_date"], "label": row["label"]}
    if row["category"] is not None:
        note["category"] = row["category"]
        if row["description"] is not None:
            note["description"] = row["description"]
    return note
