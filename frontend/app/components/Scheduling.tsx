import { useState } from "react";

export function Scheduling() {
  const [month, setMonth] = useState();   // 最初に選ばれてる月

  return (
    <div>
      <h1>日程調整</h1>
      <select value={???} onChange={(e) => ???(e.target.value)}>
        <option value="2027-01">2027年1月</option>
        <option value="2027-02">2027年2月</option>
      </select>
      <p>選択中：{???}</p>
    </div>
  );
}