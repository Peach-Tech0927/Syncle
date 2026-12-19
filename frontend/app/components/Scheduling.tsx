import { useState } from "react";
import { mockCycle } from "../types/mocks/mockCycle";
import { CandidateCalendar } from "./CandidateCalendar";
import { TCard } from "tokiwagi-ui/react";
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

  const allAnswered = mockCycle.candidates.every((c) => answers[c.id]);

  return (
    <div>
      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
        <h1>日程調整</h1>
        <span className="status-label">運営向け</span>
      </div>
      <select value={month} onChange={(e) => setMonth(e.target.value)}>
        <option value={monthFromNow(1)}>{monthFromNow(1)}</option>
        <option value={monthFromNow(2)}>{monthFromNow(2)}</option>
      </select>
      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
        <p>
          {Number(month.slice(0, 4))}年{Number(month.slice(5, 7))}月
        </p>
        {mockCycle.target_month === month && (
          <span className="status-label">受付中</span>
        )}
      </div>

      {mockCycle.target_month === month ? (
        <>
          <p>回答締め切り {formatDateTime(mockCycle.answer_deadline_at)}</p>
          {/* 親：この中の「左」と「右」が横に並ぶ */}
          <div style={{ display: "flex", flexWrap: "wrap", gap: "16px" }}>
            {/* 左 */}
            <div style={{ flex: "3 1 600px" }}>
              <p>
                「参加可」か「参加不可」を選び、カレンダーの候補日を押してください。
              </p>

              {/* ボタンの行 */}
              <div style={{ display: "flex", gap: "10px" }}>
                <button
                  onClick={() => setMode("available")}
                  style={{
                    border:
                      mode === "available"
                        ? "3px solid #A1A1AA"
                        : "1px solid #A1A1AA",
                    borderRadius: "999px",
                    backgroundColor: "#FFEBF3",
                    padding: "9px",
                  }}
                >
                  参加可
                </button>
                <button
                  onClick={() => setMode("unavailable")}
                  style={{
                    border:
                      mode === "unavailable"
                        ? "3px solid #A1A1AA"
                        : "1px solid #A1A1AA",
                    borderRadius: "999px",
                    backgroundColor: "#FFEBF3",
                    padding: "9px",
                  }}
                >
                  参加不可
                </button>
              </div>

              <CandidateCalendar
                year={calendarYear}
                month={calendarMonth}
                candidates={mockCycle.candidates}
                answers={answers}
                onSelect={(id) => setAnswers({ ...answers, [id]: mode })}
              />
            </div>
            {/* 右 */}
            <div style={{ flex: "1 1 200px" }}>
              <TCard as="section" className="surface-card">
                <p>回答内容</p>
                <p>
                  {mockCycle.progress.submitted}/{mockCycle.progress.total}
                  人が回答済み
                </p>

                {mockCycle.candidates.map((c) => (
                  <div
                    key={c.id}
                    style={{ display: "flex", justifyContent: "space-between" }}
                  >
                    <p>
                      {formatDateTime(c.starts_at)}〜{formatTime(c.ends_at)}
                    </p>
                    <p>{answerLabel(answers[c.id])}</p>
                  </div>
                ))}

                <button
                  onClick={markRestUnavailable}
                  style={{
                    border: "1px solid #A1A1AA",
                    borderRadius: "999px",
                    backgroundColor: "#FFFFFF",
                    width: "100%",
                    height: "44px",
                    fontWeight: "bold",
                  }}
                >
                  未回答を参加不可にする
                </button>
                <button
                  onClick={submitAnswers}
                  disabled={!allAnswered}
                  style={{
                    border: "1px solid #E3E3E6",
                    borderRadius: "999px",
                    backgroundColor: allAnswered ? "#F74EA8" : "#E3E3E6",
                    fontWeight: allAnswered ? "bold" : "normal",
                    padding: "9px",
                    width: "88px",
                    height: "44px",
                    marginTop: "9px",
                  }}
                >
                  送信
                </button>
                <p>全候補日に回答すると送信できます。</p>
              </TCard>
            </div>
          </div>
        </>
      ) : (
        <p>受付準備（仮）</p>
      )}
    </div>
  );
}
