import { Suspense } from "react";
import { Await, useNavigation, useRevalidator, useSearchParams } from "react-router";
import { TButton, TCard, TCardTitle, TIcon } from "tokiwagi-ui/react";
import { WeekdayCalendar } from "../components/WeekdayCalendar";
import { WeekendEvent } from "../components/WeekendEvent";
import { activityMonth, getActivityDetail, getActivityList, isWeekend } from "../utils/activities";
import { calendarDate, japanDateKey, localDateKey } from "../utils/date";
import { confirmPendingLogout } from "../utils/organizer";
import type { Route } from "./+types/check";

export async function clientLoader({ request }: Route.ClientLoaderArgs) {
  const month = activityMonth(new URL(request.url).searchParams.get("month"));
  const logoutConfirmed = confirmPendingLogout(request.signal);
  try {
    const { items, notes } = await getActivityList(month, request.signal);
    const weekend = items.flatMap((activity) => {
      const date = activity.occurrences.find((entry) => isWeekend(entry.date))?.date;
      return date ? [{ activity, date }] : [];
    });
    const weekendItems = await Promise.all(weekend.map(async (item) => {
      if (item.activity.kind !== "event") return item;
      // 一覧 API の開催日は表示月内に限られるため、イベントの全開催日は詳細から取得する。
      const detail = await getActivityDetail(item.activity.id, request.signal).catch(() => null);
      return { ...item, activity: detail ?? item.activity };
    }));
    return { month, items, notes, weekendItems, logoutConfirmed };
  } catch {
    return { month, items: null, notes: [], weekendItems: [], logoutConfirmed };
  }
}

function LogoutNotice({ confirmed }: { confirmed: boolean }) {
  return confirmed ? (
    <p className="logout-notice" role="status">
      <TIcon name="circle-check" size={20} aria-hidden="true" />ログアウトしました
    </p>
  ) : (
    <p className="logout-notice" role="alert">ログアウトを確認できませんでした。運営画面でログイン状態をご確認ください。</p>
  );
}

export default function Check({ loaderData }: Route.ComponentProps) {
  const { month: selectedMonth, items, notes, weekendItems } = loaderData;
  const [, setSearchParams] = useSearchParams();
  const navigation = useNavigation();
  const revalidator = useRevalidator();
  const today = japanDateKey(new Date());
  const [year, month] = selectedMonth.split("-").map(Number);
  const currentMonth = today.slice(0, 7);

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
      {loaderData.logoutConfirmed && (
        <Suspense fallback={null}>
          <Await resolve={loaderData.logoutConfirmed}>
            {(confirmed) => <LogoutNotice confirmed={confirmed} />}
          </Await>
        </Suspense>
      )}
      <div className="month-toolbar">
        <h1 id="month-title" aria-live="polite">{year}年{month}月</h1>
        <div className="month-controls" role="group" aria-label="表示月の移動">
          <TButton
            size="sm"
            tone="neutral-0"
            className="compact-action month-arrow"
            aria-label="前の月"
            disabled={year === 1 && month === 1}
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
      {(navigation.state === "loading" || revalidator.state === "loading") && (
        <p role="status">活動一覧を読み込んでいます。</p>
      )}
      {items === null ? (
        <TCard className="surface-card legend-card">
          <p role="alert">活動一覧を読み込めませんでした。</p>
          <TButton type="button" tone="neutral-0" onClick={() => void revalidator.revalidate()}>再試行</TButton>
        </TCard>
      ) : (
        <div className="activity-layout">
          <WeekdayCalendar year={year} month={month} today={today} items={items} notes={notes} />
          <aside className="activity-sidebar" aria-label="週末の予定と表示の見方">
            <WeekendEvent items={weekendItems} />
            <TCard as="section" className="surface-card legend-card" aria-labelledby="calendar-legend">
              <TCardTitle as="h2" id="calendar-legend" className="panel-title">表示の見方</TCardTitle>
              <p className="status-label">過ぎた日</p>
            </TCard>
          </aside>
        </div>
      )}
    </main>
  );
}
