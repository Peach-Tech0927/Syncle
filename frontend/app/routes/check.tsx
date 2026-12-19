import { useSearchParams } from "react-router";
import { TButton, TCard, TCardTitle, TIcon } from "tokiwagi-ui/react";
import { WeekdayCalendar } from "../components/WeekdayCalendar";
import { WeekendEvent } from "../components/WeekendEvent";
import { calendarDate, localDateKey } from "../utils/date";

export default function Check() {
  const [searchParams, setSearchParams] = useSearchParams();
  const today = localDateKey(new Date());
  const monthParam = searchParams.get("month") ?? "";
  const match = /^(\d{4})-(0?[1-9]|1[0-2])$/.exec(monthParam);
  const [year, month] = (match ? match.slice(1) : today.split("-")).map(Number);
  const currentMonth = today.slice(0, 7);
  const selectedMonth = localDateKey(calendarDate(year, month, 1)).slice(0, 7);

  function moveToMonth(nextMonth: string) {
    if (nextMonth === selectedMonth) return;
    setSearchParams((params) => {
      const next = new URLSearchParams(params);
      next.set("month", nextMonth);
      return next;
    });
  }

  return (
    <main className="page-shell activity-list" aria-labelledby="month-title">
      <div className="month-toolbar">
        <h1 id="month-title" aria-live="polite">{year}年{month}月</h1>
        <div className="month-controls" role="group" aria-label="表示月の移動">
          <TButton
            size="sm"
            tone="neutral-0"
            className="compact-action month-arrow"
            aria-label="前の月"
            disabled={year === 0 && month === 1}
            onClick={() => moveToMonth(localDateKey(calendarDate(year, month - 1, 1)).slice(0, 7))}
          >
            <TIcon name="chevron-left" size={20} />
          </TButton>
          <TButton
            size="sm"
            tone="neutral-0"
            weight="bold"
            className="compact-action month-reset"
            onClick={() => moveToMonth(currentMonth)}
          >
            今月に戻る
          </TButton>
          <TButton
            size="sm"
            tone="neutral-0"
            className="compact-action month-arrow"
            aria-label="次の月"
            disabled={year === 9999 && month === 12}
            onClick={() => moveToMonth(localDateKey(calendarDate(year, month + 1, 1)).slice(0, 7))}
          >
            <TIcon name="chevron-right" size={20} />
          </TButton>
        </div>
      </div>
      <div className="activity-layout">
        <WeekdayCalendar year={year} month={month} today={today} />
        <aside className="activity-sidebar" aria-label="週末の予定と表示の見方">
          <WeekendEvent month={selectedMonth} />
          <TCard as="section" className="surface-card legend-card" aria-labelledby="calendar-legend">
            <TCardTitle as="h2" id="calendar-legend" className="panel-title">表示の見方</TCardTitle>
            <p className="status-label">過ぎた日</p>
          </TCard>
        </aside>
      </div>
    </main>
  );
}
