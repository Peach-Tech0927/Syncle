"""回答締切を過ぎた対面活動の調整回を集計する。"""

from datetime import UTC, datetime

from services.d1 import run_batch


async def aggregate_due_cycles(db, scheduled_at: datetime) -> None:
    # 保存日時は秒単位の UTC。締切の秒が終わってから集計する。
    cutoff = scheduled_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    due = await db.prepare("""
        SELECT id FROM scheduling_cycles
        WHERE status IN ('collecting', 'processing') AND answer_deadline_at < ?
        ORDER BY answer_deadline_at, id
    """).bind(cutoff).all()
    for row in due["results"]:
        cycle_id = row["id"]
        try:
            await _aggregate_cycle(db, cycle_id)
        except Exception as exc:
            # この回は次回も対象になる。他の調整回は続けて処理する。
            print(f"scheduling: {cycle_id} の集計に失敗しました: {exc}")


async def _aggregate_cycle(db, cycle_id: str) -> None:
    await db.prepare("""
        UPDATE scheduling_cycles SET status = 'processing'
        WHERE id = ? AND status = 'collecting'
    """).bind(cycle_id).run()

    # 回答は受付開始時点のメンバーに限られ、1人につき同じ候補日の選択は1件。
    # 選択行がある候補日だけを数えるので、対象者0人でも候補は作られない。
    insert_results = db.prepare("""
        INSERT INTO scheduling_candidate_results (cycle_id, candidate_id, available_count)
        SELECT c.id, ch.candidate_id, COUNT(*)
        FROM scheduling_cycles AS c
        JOIN scheduling_responses AS r ON r.cycle_id = c.id
        JOIN scheduling_response_choices AS ch
            ON (ch.cycle_id, ch.organizer_id) = (r.cycle_id, r.organizer_id)
        WHERE c.id = ? AND c.status = 'processing' AND r.submitted_at <= c.answer_deadline_at
        GROUP BY ch.candidate_id
        HAVING COUNT(*) = (SELECT COUNT(*) FROM scheduling_cycle_members WHERE cycle_id = c.id)
    """).bind(cycle_id)
    finish = db.prepare("""
        UPDATE scheduling_cycles
        SET status = CASE WHEN EXISTS (
            SELECT 1 FROM scheduling_candidate_results WHERE cycle_id = scheduling_cycles.id
        ) THEN 'aggregated' ELSE 'no_match' END
        WHERE id = ? AND status = 'processing'
    """).bind(cycle_id)
    # 後続のバッチは確定済みの状態を見て両方の書き込みを省く。失敗時は結果も取り消される。
    await run_batch(db, [insert_results, finish])
