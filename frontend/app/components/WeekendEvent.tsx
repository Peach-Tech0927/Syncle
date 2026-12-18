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
        <p>イベント</p>
        <p>今月の土日の活動は現状ありません。</p>
      </>
    );
  }

  return (
    <>
      <p>イベント</p>
      {weekendActivities.map((a) => {
        const dates = weekendOccurrences.filter((o) => o.activity_id === a.id);
        return (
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
            <p>{a.title}</p>
            <p>{makeDate(dates[0].local_date)}</p>
            <p>～{makeDay(dates[dates.length - 1].local_date)}</p>
          </Link>
        );
      })}
    </>
  );
}
