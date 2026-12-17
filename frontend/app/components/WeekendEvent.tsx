import { activityOccurrences, activities } from "../mock";
import { makeDate, makeDay } from "../utils/date";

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
  return (
    <>
      <p>イベント</p>
      {weekendActivities.map((a) => {
        const dates = weekendOccurrences.filter((o) => o.activity_id === a.id);
        return (
          <div key={a.id}>
            <p>{a.title}</p>
            <p>{makeDate(dates[0].local_date)}</p>
            <p>～{makeDay(dates[dates.length - 1].local_date)}</p>
          </div>
        );
      })}
    </>
  );
}
