import { useState } from "react";
import { monthFromNow, formatDeadline } from "../utils/month";
import { mockCycle } from "../types/mocks/scheduling";

export function Scheduling() {
  const [month, setMonth] = useState(monthFromNow(1));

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
          <p>回答締め切り {formatDeadline(mockCycle.answer_deadline_at)}</p>
          <p>自動調整期限 {formatDeadline(mockCycle.decision_deadline_at)}</p>
        </>
      ) : (
        <p>受付準備（仮）</p>
      )}
    </div>
  );
}
