"""D1 からのデータ取得。"""

import datetime as dt
import json
from typing import Any

JST = dt.timezone(dt.timedelta(hours=9), name="JST")

# activities には掲載済みの予定だけが保存される。local_date は日本時間の YYYY-MM-DD。
MONTH_ACTIVITIES_SQL = """
SELECT a.id, a.kind, a.title, a.status, a.location_json,
       o.local_date, o.starts_at, o.ends_at
FROM activity_occurrences AS o
JOIN activities AS a ON a.id = o.activity_id
WHERE o.local_date BETWEEN ? AND ?
ORDER BY o.local_date, o.starts_at, a.id, o.id
"""
MONTH_NOTES_SQL = """
SELECT local_date, label
FROM calendar_notes
WHERE local_date BETWEEN ? AND ?
ORDER BY local_date, label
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


async def list_month_activities(env: Any, month: str) -> dict[str, Any]:
    """検証済みの month（YYYY-MM）に開催日がある予定と、その月の注記を返す。

    複数日の予定は1件にまとめ、occurrences には対象月の開催日だけを含める。
    """
    # YYYY-MM-DD の文字列比較なので、31日がない月でも月末まで正しく絞り込める。
    date_range = (f"{month}-01", f"{month}-31")
    activities = await env.DB.prepare(MONTH_ACTIVITIES_SQL).bind(*date_range).all()
    notes = await env.DB.prepare(MONTH_NOTES_SQL).bind(*date_range).all()

    items: dict[str, dict[str, Any]] = {}
    for row in activities["results"]:
        item = items.setdefault(row["id"], {
            "id": row["id"],
            "kind": row["kind"],
            "title": row["title"],
            "status": row["status"],
            "location": _location(row["kind"], row["location_json"]),
            "occurrences": [],
        })
        item["occurrences"].append({
            "date": row["local_date"],
            "starts_at": _to_jst(row["starts_at"]),
            "ends_at": _to_jst(row["ends_at"]),
        })

    return {
        "month": month,
        "time_zone": "Asia/Tokyo",
        "items": list(items.values()),
        "notes": [{"date": row["local_date"], "label": row["label"]} for row in notes["results"]],
    }
