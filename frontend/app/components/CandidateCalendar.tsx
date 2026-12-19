import { TCard } from "tokiwagi-ui/react";
import { makeWeekdayWeeks } from "../utils/date";

export function CandidateCalendar({
  year,
  month,
}: {
  year: number;
  month: number;
}) {
  const weekdays = ["月", "火", "水", "木", "金"];
  const weeks = makeWeekdayWeeks(year, month);

  return (
    <TCard
      as="section"
      className="surface-card weekday-panel"
      aria-labelledby="weekday-title"
    >
      <table className="weekday-table">
        <thead>
          <tr>
            {weekdays.map((day) => (
              <th key={day} scope="col">
                {day}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={week.find((date) => date !== null)}>
              {week.map((date, column) => (
                <td key={weekdays[column]}>{date && Number(date.slice(-2))}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </TCard>
  );
}
