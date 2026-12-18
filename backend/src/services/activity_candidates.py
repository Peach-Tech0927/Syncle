"""集計済みの調整回から、掲載できる対面活動の候補日を取得する。"""

from datetime import datetime

from schemas import RegistrationCandidate, RegistrationCandidateList
from services.registration import JST

# 集計結果に保存された候補日と参加可能人数を返し、ここでは再集計しない。
CANDIDATES_SQL = """
SELECT r.cycle_id, r.candidate_id, s.title, c.starts_at, c.ends_at,
       r.available_count, a.id AS activity_id
FROM scheduling_cycles AS s
JOIN scheduling_candidate_results AS r ON r.cycle_id = s.id
JOIN scheduling_candidates AS c ON (c.cycle_id, c.id) = (r.cycle_id, r.candidate_id)
LEFT JOIN activities AS a ON (a.cycle_id, a.candidate_id) = (r.cycle_id, r.candidate_id)
WHERE s.target_month = ? AND s.status = 'aggregated'
ORDER BY c.starts_at, c.ends_at, r.candidate_id
"""


def _candidate(row) -> RegistrationCandidate:
    return RegistrationCandidate(
        cycle_id=row["cycle_id"],
        candidate_id=row["candidate_id"],
        title=row["title"],
        starts_at=datetime.fromisoformat(row["starts_at"]).astimezone(JST),
        ends_at=datetime.fromisoformat(row["ends_at"]).astimezone(JST),
        available_count=row["available_count"],
        registration_status="registered" if row["activity_id"] else "unregistered",
        activity_id=row["activity_id"],
    )


async def list_activity_candidates(db, month: str) -> RegistrationCandidateList:
    """検証済みの month（YYYY-MM）を対象とする、集計済みの候補日を開催日時の昇順で返す。"""
    result = await db.prepare(CANDIDATES_SQL).bind(month).all()
    return RegistrationCandidateList(month=month, items=[_candidate(row) for row in result["results"]])
