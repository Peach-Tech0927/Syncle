import { Link } from "react-router";
import { TCard, TCardTitle, TIcon } from "tokiwagi-ui/react";
import { locationLabel, type ActivityList } from "../utils/activities";
import { calendarDate, japanTime, localDateKey, makeDay } from "../utils/date";

const weekdays = ["月", "火", "水", "木", "金"];

function CalendarDay({ date, today, items, notes }: ActivityList & { date: string; today: string }) {
  const entries = items.flatMap((activity) =>
    activity.occurrences.filter((occurrence) => occurrence.date === date).map((occurrence) => ({ activity, occurrence })),
  );
  const dayNotes = notes.filter((note) => note.date === date);
  const day = Number(date.slice(-2));
  const past = date < today;
  const state = past ? "past" : entries.length > 0 ? "scheduled" : "open";

  return (
    <div className="calendar-day" data-state={state}>
      <time className="calendar-day-number" dateTime={date} aria-current={date === today ? "date" : undefined}>
        <span className="calendar-desktop-date">{day}</span>
        <span className="calendar-mobile-date">{makeDay(date)}</span>
      </time>
      <div className="calendar-entries">
        {entries.map(({ activity, occurrence }, index) => (
          <Link
            key={activity.id + ":" + index}
            className="calendar-day-link calendar-entry"
            to={"/activities/" + encodeURIComponent(activity.id) + "?date=" + date}
          >
            <span className="calendar-day-details">
              <strong>{activity.kind === "activity" ? locationLabel(activity) ?? activity.title : activity.title}</strong>
              {occurrence.starts_at && (
                <span className="calendar-time">
                  {japanTime(occurrence.starts_at)}{occurrence.ends_at && "〜" + japanTime(occurrence.ends_at)}
                </span>
              )}
              {(past || activity.status === "completed") && <span className="calendar-note calendar-ended">終了</span>}
            </span>
            <span className="calendar-chevron"><TIcon name="chevron-right" size={16} /></span>
          </Link>
        ))}
        {dayNotes.map((note, index) => note.category === "school" ? (
          <span className="calendar-note calendar-school-note" key={"school:" + index}>
            <span className="calendar-note-category">学校関係</span>
            {note.label}{note.description && "（" + note.description + "）"}
          </span>
        ) : (
          <span className="calendar-note" key={note.label + ":" + index}>{note.label}</span>
        ))}
      </div>
    </div>
  );
}

export function WeekdayCalendar({ year, month, today, items, notes }: ActivityList & {
  year: number;
  month: number;
  today: string;
}) {
  const firstWeekday = calendarDate(year, month, 1).getDay();
  const lastDay = calendarDate(year, month + 1, 0).getDate();
  const weeks = Array.from({ length: Math.ceil((firstWeekday + lastDay) / 7) }, (_, week) =>
    weekdays.map((_, weekday) => {
      const day = week * 7 + weekday + 2 - firstWeekday;
      return day >= 1 && day <= lastDay ? localDateKey(calendarDate(year, month, day)) : null;
    }),
  ).filter((week) => week.some((date) => date !== null));
  const dates = weeks.flat().filter((date) => date !== null);

  return (
    <TCard as="section" className="surface-card weekday-panel" aria-labelledby="weekday-title">
      <TCardTitle as="h2" id="weekday-title" className="panel-title">平日の予定</TCardTitle>
      <table className="weekday-table" aria-labelledby="weekday-title">
        <thead><tr>{weekdays.map((day) => <th key={day} scope="col">{day}</th>)}</tr></thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={week.find((date) => date !== null)}>
              {week.map((date, column) => (
                <td key={weekdays[column]}>
                  {date && <CalendarDay date={date} today={today} items={items} notes={notes} />}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <ul className="weekday-agenda" aria-labelledby="weekday-title">
        {dates.map((date) => <li key={date}><CalendarDay date={date} today={today} items={items} notes={notes} /></li>)}
      </ul>
    </TCard>
  );
}
