import { useState } from "react";
import { monthFromNow } from "../utils/month";

export function Scheduling() {
  const [month, setMonth] = useState(monthFromNow(???));

  return (
    <div>
      <h1>日程調整</h1>
      <select value={???} onChange={(e) => ???(e.target.value)}>
        <option value={monthFromNow(1)}>{monthFromNow(1)}</option>
        <option value={monthFromNow(2)}>{monthFromNow(2)}</option>
      </select>
      <p>選択中：{???}</p>
    </div>
  );
}