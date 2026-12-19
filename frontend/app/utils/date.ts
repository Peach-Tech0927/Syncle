const youbi = ["日", "月", "火", "水", "木", "金", "土"];
const weekdays = ["月", "火", "水", "木", "金"];

export function calendarDate(year: number, month: number, day: number) {
  const date = new Date(0);
  date.setFullYear(year, month - 1, day);
  date.setHours(0, 0, 0, 0);
  return date;
}

export function localDateKey(date: Date) {
  const year = String(date.getFullYear()).padStart(4, "0");
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function makeDate(date: string) {
  const [year, month, day] = date.split("-").map((p) => Number(p));
  const datedata = calendarDate(year, month, day);
  const youbiData = youbi[datedata.getDay()];
  return `${year}年${month}月${day}日（${youbiData}）`;
}

export function makeDay(date: string) {
  const [year, month, day] = date.split("-").map((p) => Number(p));
  const datedata = calendarDate(year, month, day);
  const youbiData = youbi[datedata.getDay()];
  return `${day}日（${youbiData}）`;
}

export function eventDateLabels(dates: string[]) {
  const [first, ...remaining] = [...new Set(dates)].sort();
  if (!first) return [];
  const last = remaining.at(-1);
  const [year, month, day] = first.split("-").map(Number);
  if (
    last &&
    remaining.every(
      (date, index) =>
        date === localDateKey(calendarDate(year, month, day + index + 1)),
    )
  ) {
    const end =
      first.slice(0, 7) === last.slice(0, 7) ? makeDay(last) : makeDate(last);
    return [makeDate(first), `〜${end}`];
  }
  return [first, ...remaining].map(makeDate);
}

export function makeWeekdayWeeks(
  year: number,
  month: number,
): (string | null)[][] {
  const firstWeekday = calendarDate(year, month, 1).getDay();
  const lastDay = calendarDate(year, month + 1, 0).getDate();
  const weeks = Array.from(
    { length: Math.ceil((firstWeekday + lastDay) / 7) },
    (_, week) =>
      weekdays.map((_, weekday) => {
        const day = week * 7 + weekday + 2 - firstWeekday;
        return day >= 1 && day <= lastDay
          ? localDateKey(calendarDate(year, month, day))
          : null;
      }),
  ).filter((week) => week.some((date) => date !== null));
  return weeks;
}
