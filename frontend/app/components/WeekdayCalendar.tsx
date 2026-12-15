type Props = {
  year: number;
  month: number;
};

export function WeekdayCalendar({ year, month }: Props) {
  const first = new Date(year, month - 1, 1);
  const last = new Date(year, month, 0);
  const firstDay = first.getDay(); // 1日の曜日（0=日曜）
  const lastDate = last.getDate(); // 末日

  const weeks: (number | null)[][] = []; // 週の配列（tbody の代わり）
  let date = 1;
  let skip = true;

  for (let row = 0; row < 6; row++) {
    const week: (number | null)[] = []; // 1週間分（tr の代わり）
    for (let col = 0; col < 7; col++) {
      if (row === 0 && firstDay === col) {
        skip = false;
      }
      if (date > lastDate) {
        skip = true;
      }
      week.push(skip ? null : date++); // td の代わり。空のマスは null
    }
    weeks.push(week);
  }

  const dayOfTheWeek = ["月", "火", "水", "木", "金"];

  return (
    <table style={{ borderCollapse: "separate", borderSpacing: "8px" }}>
      <thead>
        <tr>
          {dayOfTheWeek.map((d) => (
            <th key={d}>{d}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {weeks.map((week, i) => (
          <tr key={i}>
            {week.slice(1, 6).map((d, j) => (
              <td
                key={j}
                style={{
                  border: d !== null ? "1px solid #ddd" : "none",
                  borderRadius: "8px",
                }}
              >
                {d ?? ""}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
