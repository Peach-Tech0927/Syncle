import { useState } from "react";
import { mockCycle } from "../types/mocks/mockCycle";
import { CandidateCalendar } from "./CandidateCalendar";
import {
  monthFromNow,
  formatDateTime,
  formatTime,
  answerLabel,
} from "../utils/month";

export function Scheduling() {
  const [month, setMonth] = useState(monthFromNow(1));
  const [mode, setMode] = useState("available");

  const [answers, setAnswers] = useState<Record<string, string>>(() => {
    const first: Record<string, string> = {};
    const saved = mockCycle.my_response;
    if (saved === null) return first;
    mockCycle.candidates.forEach((c) => {
      if (saved.available_candidate_ids.includes(c.id)) {
        first[c.id] = "available";
      } else {
        first[c.id] = "unavailable";
      }
    });
    return first;
  });

  function markRestUnavailable() {
    const next = { ...answers };
    mockCycle.candidates.forEach((c) => {
      if (answers[c.id] === undefined) {
        next[c.id] = "unavailable";
      }
    });
    setAnswers(next);
  }

  function submitAnswers() {
    const forSubmit: string[] = [];
    mockCycle.candidates.forEach((c) => {
      if (answers[c.id] === "available") forSubmit.push(c.id);
    });
    console.log(forSubmit);
    fetch(`/api/scheduling/${mockCycle.id}/my-response`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ available_candidate_ids: forSubmit }),
    }).then((res) => console.log(res.status));
  }

  const [calendarYear, calendarMonth] = mockCycle.target_month
    .split("-")
    .map((p) => Number(p));

  return (
    <div>
      <h1>日程調整</h1>
      <select value={month} onChange={(e) => setMonth(e.target.value)}>
        <option value={monthFromNow(1)}>{monthFromNow(1)}</option>
        <option value={monthFromNow(2)}>{monthFromNow(2)}</option>
      </select>
      <p>選択中：{month}</p>

      {mockCycle.target_month === month ? (
        <>
          <p>回答画面（仮）</p>
          <p>
            {mockCycle.progress.submitted}/{mockCycle.progress.total}
            人が回答済み
          </p>
          <p>回答締め切り {formatDateTime(mockCycle.answer_deadline_at)}</p>
          <p>自動調整期限 {formatDateTime(mockCycle.decision_deadline_at)}</p>
          <button onClick={() => setMode("available")}>参加可</button>
          <button onClick={() => setMode("unavailable")}>参加不可</button>
          <p>{mode}</p>
          <button onClick={markRestUnavailable}>未回答を参加不可にする</button>

          {mockCycle.candidates.map((c) => {
            return (
              <div key={c.id}>
                <button
                  onClick={() => setAnswers({ ...answers, [c.id]: mode })}
                >
                  {formatDateTime(c.starts_at)}~{formatTime(c.ends_at)}
                </button>
                <p>{answerLabel(answers[c.id])}</p>
              </div>
            );
          })}
          <button
            onClick={submitAnswers}
            disabled={!mockCycle.candidates.every((c) => answers[c.id])}
          >
            回答を送信
          </button>
          <CandidateCalendar
            year={calendarYear}
            month={calendarMonth}
            candidates={mockCycle.candidates}
            answers={answers}
          />
        </>
      ) : (
        <p>受付準備（仮）</p>
      )}
    </div>
  );
}
