import { Link } from "react-router";
import { activities, activityOccurrences, calendarNotes } from "../mock";

type Props = {
  year: number;
  month: number;
};

const dayOfTheWeek = ["月", "火", "水", "木", "金"];

export function WeekdayCalendar({ year, month }: Props) {
  const first = new Date(year, month - 1, 1);
  const last = new Date(year, month, 0);
  const firstDay = first.getDay(); // 1日の曜日（0=日曜）
  const lastDate = last.getDate(); // 末日

  const weeks: (number | null)[][] = [];
  let date = 1;
  let skip = true;

  for (let row = 0; row < 6; row++) {
    const week: (number | null)[] = [];
    for (let col = 0; col < 7; col++) {
      if (row === 0 && firstDay === col) {
        skip = false;
      }
      if (date > lastDate) {
        skip = true;
      }
      week.push(skip ? null : date++);
    }
    weeks.push(week);
  }

  return (
    <>
      <p style={{ fontWeight: "bold" }}>平日の予定</p>
      <table
        style={{
          borderCollapse: "separate",
          borderSpacing: "8px",
          width: "100%",
          margin: "0 auto",
          tableLayout: "fixed",
        }}
      >
        <thead>
          <tr>
            {dayOfTheWeek.map((d) => (
              <th key={d}>{d}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks
            .filter((week) => week.slice(1, 6).some((d) => d !== null))
            .map((week, i) => (
              <tr key={i}>
                {week.slice(1, 6).map((d, j) => {
                  const dateStr = `${year}-${String(month).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
                  const occ = activityOccurrences.find(
                    (o) => o.local_date === dateStr,
                  );
                  const activity = occ
                    ? activities.find((a) => a.id === occ.activity_id)
                    : undefined;
                  const note = calendarNotes.find(
                    (n) => n.local_date === dateStr,
                  );

                  return (
                    <td
                      key={j}
                      style={{
                        border: activity
                          ? "1px solid #F184B7"
                          : d !== null
                            ? "1px solid #e3e3e6"
                            : "none",
                        borderRadius: "8px",
                        height: "85px",
                        textAlign: "center",
                        verticalAlign: "top",
                        backgroundColor: activity ? "#FDEDF5" : "white",
                      }}
                    >
                      {activity && occ ? (
                        <Link
                          to={`/activities/${activity.id}?month=${year}-${month}`}
                          style={{
                            display: "block",
                            height: "100%",
                            color: "inherit",
                            textDecoration: "none",
                          }}
                        >
                          {d}
                          <div>
                            {activity.location_json?.building}
                            {activity.location_json?.room}
                            <br />
                            {occ.starts_at}〜{occ.ends_at}
                          </div>
                          {note && <div>{note.label}</div>}
                        </Link>
                      ) : (
                        <>
                          {d ?? ""}
                          {note && <div>{note.label}</div>}
                        </>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
        </tbody>
      </table>
    </>
  );
}
