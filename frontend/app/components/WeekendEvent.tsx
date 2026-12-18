import { activityOccurrences, activities } from "../mock";
import { makeDate } from "../utils/date";
import { Link } from "react-router";

export function WeekendEvent({ year, month }: { year: number; month: number }) {
  const weekendOccurrences = activityOccurrences.filter((o) => {
    const [y, m, day] = o.local_date.split("-").map((p) => Number(p));
    const d = new Date(y, m - 1, day);
    return y === year && m === month && [0, 6].includes(d.getDay());
  });
  const weekendActivities = activities.filter((a) =>
    weekendOccurrences.some((o) => a.id === o.activity_id),
  );

  if (weekendActivities.length === 0) {
    return (
      <>
        <p style={{ fontWeight: "bold" }}>イベント</p>
        <p>今月の土日の活動は現状ありません。</p>
      </>
    );
  }

  return (
    <>
      <p style={{ fontWeight: "bold" }}>イベント</p>
      {weekendActivities.map((a) => {
        const dates = activityOccurrences
          .filter((o) => o.activity_id === a.id)
          .sort((x, y) => x.local_date.localeCompare(y.local_date));
        return (
          <div
            key={a.id}
            style={{
              backgroundColor: "#FFEBF3",
              border: "1px solid #A1A1AA",
              borderRadius: "10px",
            }}
          >
            <Link
              to={`/activities/${a.id}?date=${dates[0].local_date}`}
              style={{
                display: "block",
                height: "100%",
                color: "inherit",
                textDecoration: "none",
              }}
            >
              <div style={{ paddingLeft: "15px" }}>
                <p style={{ fontWeight: "bold" }}>{a.title}</p>
                {dates.map((o) => (
                  <p key={o.id}>{makeDate(o.local_date)}</p>
                ))}
              </div>
            </Link>
          </div>
        );
      })}
    </>
  );
}
