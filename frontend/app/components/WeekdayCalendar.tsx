import { Link } from "react-router";
import { TCard, TCardTitle, TIcon } from "tokiwagi-ui/react";
import { activities, activityOccurrences, calendarNotes } from "../mock";
import { calendarDate, localDateKey, makeDay } from "../utils/date";

const weekdays = ["月", "火", "水", "木", "金"];

function CalendarDay({ date, today }: { date: string; today: string }) {
  const occurrence = activityOccurrences.find((entry) => entry.local_date === date);
  const activity = occurrence && activities.find((entry) => entry.id === occurrence.activity_id);
  const note = calendarNotes.find((entry) => entry.local_date === date);
  const day = Number(date.slice(-2));
  const past = date < today;
  const current = date === today;
  const state = past ? "past" : activity ? "scheduled" : "open";
  const dayLabel = (
    <time className="calendar-day-number" dateTime={date} aria-current={current ? "date" : undefined}>
      <span className="calendar-desktop-date">{day}</span>
      <span className="calendar-mobile-date">{makeDay(date)}</span>
    </time>
  );

  if (!activity || !occurrence) {
    return (
      <div className="calendar-day" data-state={state}>
        {dayLabel}
        {note && <span className="calendar-note">{note.label}</span>}
      </div>
    );
  }

  const location = activity.location_json;
  return (
    <Link
      className="calendar-day calendar-day-link"
      data-state={state}
      to={`/activities/${activity.id}?date=${date}`}
    >
      {dayLabel}
      <span className="calendar-day-details">
        <strong>{location ? `${location.building}${location.room}` : activity.title}</strong>
        {occurrence.starts_at && (
          <span className="calendar-time">
            {occurrence.starts_at}{occurrence.ends_at && `〜${occurrence.ends_at}`}
          </span>
        )}
        {past && <span className="calendar-note calendar-ended">終了</span>}
        {note && <span className="calendar-note">{note.label}</span>}
      </span>
      <span className="calendar-chevron"><TIcon name="chevron-right" size={16} /></span>
    </Link>
  );
}

export function WeekdayCalendar({ year, month, today }: { year: number; month: number; today: string }) {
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
                  {date && <CalendarDay date={date} today={today} />}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <ul className="weekday-agenda" aria-labelledby="weekday-title">
        {dates.map((date) => <li key={date}><CalendarDay date={date} today={today} /></li>)}
      </ul>
    </TCard>
  );
}
