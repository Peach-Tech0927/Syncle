"""調整回の詳細。認証済みの運営 ID は呼び出し側が渡す。"""

import json
from datetime import datetime, timedelta, timezone
from typing import Any

JST = timezone(timedelta(hours=9))

# 回答人数は回答済みの行数と、受付開始時に登録した回答対象者の数。本人の回答は認証済みの運営 ID で絞る。
CYCLE_SQL = """
SELECT c.id, c.title, c.status, c.target_month, c.answer_deadline_at, c.decision_deadline_at,
       (SELECT COUNT(*) FROM scheduling_responses AS r WHERE r.cycle_id = c.id) AS submitted,
       (SELECT COUNT(*) FROM scheduling_cycle_members AS m WHERE m.cycle_id = c.id) AS total,
       mine.submitted_at AS my_submitted_at
FROM scheduling_cycles AS c
LEFT JOIN scheduling_responses AS mine ON mine.cycle_id = c.id AND mine.organizer_id = ?
WHERE c.id = ?
"""
# 日時は固定桁の UTC 文字列なので、文字列順が開催順になる。
CANDIDATES_SQL = """
SELECT c.id, c.starts_at, c.ends_at, c.location_json,
       r.candidate_id IS NOT NULL AS eligible,
       choice.candidate_id IS NOT NULL AS chosen
FROM scheduling_candidates AS c
LEFT JOIN scheduling_candidate_results AS r
    ON r.cycle_id = c.cycle_id AND r.candidate_id = c.id
LEFT JOIN scheduling_response_choices AS choice
    ON choice.cycle_id = c.cycle_id AND choice.candidate_id = c.id AND choice.organizer_id = ?
WHERE c.cycle_id = ?
ORDER BY c.starts_at, c.id
"""


def _jst(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(JST)


def _result(status: str, candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """受付中・集計中は null。集計後は集計結果に残った候補日をすべて返す。"""
    if status == "aggregated":
        return {"eligible_candidate_ids": [row["id"] for row in candidates if row["eligible"]]}
    if status == "no_match":
        return {"reason": "no_eligible_candidate"}
    return None


async def get_cycle(db, cycle_id: str, organizer_id: str) -> dict[str, Any] | None:
    """調整回の最新状態を返す。調整回がなければ None を返す。

    回答対象者に含まれない運営も閲覧でき、その場合の本人の回答は null になる。
    """
    cycle = await db.prepare(CYCLE_SQL).bind(organizer_id, cycle_id).first()
    if not cycle:
        return None
    candidates = (await db.prepare(CANDIDATES_SQL).bind(organizer_id, cycle_id).all())["results"]

    my_response = None
    if cycle.my_submitted_at is not None:
        my_response = {
            "submitted_at": _jst(cycle.my_submitted_at),
            "available_candidate_ids": [row["id"] for row in candidates if row["chosen"]],
        }
    return {"cycle": {
        "id": cycle.id,
        "kind": "activity",
        "title": cycle.title,
        "status": cycle.status,
        "target_month": cycle.target_month,
        "answer_deadline_at": _jst(cycle.answer_deadline_at),
        "decision_deadline_at": _jst(cycle.decision_deadline_at),
        "candidates": [
            {
                "id": row["id"],
                "starts_at": _jst(row["starts_at"]),
                "ends_at": _jst(row["ends_at"]),
                "location": json.loads(row["location_json"]) if row["location_json"] else None,
            }
            for row in candidates
        ],
        "progress": {"submitted": cycle.submitted, "total": cycle.total},
        "my_response": my_response,
        "result": _result(cycle.status, candidates),
    }}
