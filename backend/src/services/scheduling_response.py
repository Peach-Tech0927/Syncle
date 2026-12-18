"""本人の参加可能日の保存。認証済みの運営 ID は呼び出し側が渡す。"""

from datetime import datetime

from errors import ANSWERS_CLOSED_BODY, NOT_FOUND_BODY, VALIDATION_ERROR_BODY, AccessError, ApiFailure
from schemas import MyResponse, Progress, ResponseSelection, SavedResponse
from services.d1 import run_batch
from store import JST

# 受付中で、回答締切の秒を過ぎていない。締切は秒単位の UTC 文字列で保存し、その秒中は受け付ける。
# 現在時刻は文を実行する時点の D1 の時計で求め、1つの文の中では同じ時刻になる。
ACCEPTING = "c.status = 'collecting' AND unixepoch(c.answer_deadline_at) >= unixepoch('now')"

# 調整回の受付状態と本人が回答対象者かを、候補日ごとの行に付けて1回で取得する。
STATE_SQL = f"""
SELECT {ACCEPTING} AS accepting,
       EXISTS (SELECT 1 FROM scheduling_cycle_members AS m
               WHERE m.cycle_id = c.id AND m.organizer_id = ?) AS is_member,
       k.id AS candidate_id
FROM scheduling_cycles AS c
LEFT JOIN scheduling_candidates AS k ON k.cycle_id = c.id
WHERE c.id = ?
ORDER BY k.starts_at, k.id
"""
# 締切の判定と回答日時は、書き込む時点の同じ時刻から求める。
# 受付終了後は submitted_at が NULL になり、NOT NULL 制約で一括処理全体を取り消す。
# 受付の終了と集計は状態の更新から始まるため、書き込みは必ずどちらか一方の前後に並ぶ。
UPSERT_RESPONSE_SQL = f"""
INSERT INTO scheduling_responses (cycle_id, organizer_id, submitted_at)
VALUES (?, ?, (SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
               FROM scheduling_cycles AS c WHERE c.id = ? AND {ACCEPTING}))
ON CONFLICT (cycle_id, organizer_id) DO UPDATE SET submitted_at = excluded.submitted_at
RETURNING submitted_at
"""
DELETE_CHOICES_SQL = """
DELETE FROM scheduling_response_choices WHERE cycle_id = ? AND organizer_id = ?
"""
INSERT_CHOICE_SQL = """
INSERT INTO scheduling_response_choices (cycle_id, organizer_id, candidate_id) VALUES (?, ?, ?)
"""
PROGRESS_SQL = """
SELECT (SELECT COUNT(*) FROM scheduling_responses WHERE cycle_id = ?) AS submitted,
       (SELECT COUNT(*) FROM scheduling_cycle_members WHERE cycle_id = ?) AS total
"""


async def _accepting_candidate_ids(db, organizer_id: str, cycle_id: str) -> list[str]:
    """回答を受け付けられる場合は、調整回の候補日IDを日時順に返す。"""
    rows = (await db.prepare(STATE_SQL).bind(organizer_id, cycle_id).all()).results
    if not rows:
        raise ApiFailure(404, NOT_FOUND_BODY)
    if not rows[0].is_member:
        raise AccessError(403)
    if not rows[0].accepting:
        raise ApiFailure(409, ANSWERS_CLOSED_BODY)
    return [row.candidate_id for row in rows if row.candidate_id is not None]


def _statements(db, organizer_id: str, cycle_id: str, chosen: list[str]):
    owner = (cycle_id, organizer_id)
    yield db.prepare(UPSERT_RESPONSE_SQL).bind(*owner, cycle_id)
    # 回答は丸ごと置き換える。選ばれなかった候補日は参加不可になる。
    yield db.prepare(DELETE_CHOICES_SQL).bind(*owner)
    for candidate_id in chosen:
        yield db.prepare(INSERT_CHOICE_SQL).bind(*owner, candidate_id)
    yield db.prepare(PROGRESS_SQL).bind(cycle_id, cycle_id)


async def save_my_response(
    db, organizer_id: str, cycle_id: str, selection: ResponseSelection,
) -> SavedResponse:
    """本人の回答を保存し、200 の本文を返す。業務上の失敗は例外で伝える。"""
    candidate_ids = await _accepting_candidate_ids(db, organizer_id, cycle_id)
    selected = set(selection.available_candidate_ids)
    if not selected <= set(candidate_ids):
        raise ApiFailure(422, VALIDATION_ERROR_BODY)
    chosen = [candidate_id for candidate_id in candidate_ids if candidate_id in selected]

    statements = list(_statements(db, organizer_id, cycle_id, chosen))
    try:
        results = await run_batch(db, statements)
    except Exception:
        # 受付の終了や締切と競合した場合は、失敗後の時刻と状態から理由を返す。受付中のままなら想定外の失敗。
        await _accepting_candidate_ids(db, organizer_id, cycle_id)
        raise
    submitted_at = datetime.fromisoformat(results[0].results[0].submitted_at)
    progress = results[len(statements) - 1].results[0]
    return SavedResponse(
        my_response=MyResponse(
            submitted_at=submitted_at.astimezone(JST), available_candidate_ids=chosen,
        ),
        progress=Progress(submitted=progress.submitted, total=progress.total),
    )
