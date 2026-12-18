import { activityOccurrences, activities } from "../mock";
import { makeDate, makeDay } from "../utils/date";
import { Link } from "react-router";

export function WeekendEvent({ year, month }: { year: number; month: number }) {
  const weekendOccurrences = activityOccurrences.filter((o) => {
    const d = new Date(o.local_date);
    return (
      d.getFullYear() === year &&
      d.getMonth() + 1 === month &&
      [0, 6].includes(d.getDay())
    );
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
        const dates = weekendOccurrences.filter((o) => o.activity_id === a.id);
        return (
          <div
            style={{
              backgroundColor: " #FFEBF3",
              border: "1px solid #A1A1AA",
              borderRadius: "10px",
            }}
          >
            <Link
              key={a.id}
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
                <p style={{ color: "#686873" }}>
                  {makeDate(dates[0].local_date)}
                </p>
                <p style={{ color: "#686873" }}>
                  ～{makeDay(dates[dates.length - 1].local_date)}
                </p>
              </div>
            </Link>
          </div>
        );
      })}
    </>
  );
}
