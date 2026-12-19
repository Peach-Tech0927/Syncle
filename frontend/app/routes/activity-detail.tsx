import { useRevalidator, useSearchParams } from "react-router";
import { TButton, TCard, TCardTitle, TLink, TLinkButton, TText } from "tokiwagi-ui/react";
import { DeleteActivityButton } from "../components/DeleteActivityButton";
import { getActivityDetail, locationLabel } from "../utils/activities";
import { eventDateLabels, japanDateKey, japanTime, makeDate } from "../utils/date";
import { useAppLink } from "../utils/navigation";
import type { Route } from "./+types/activity-detail";

export async function clientLoader({ params, request }: Route.ClientLoaderArgs) {
  try {
    return { activity: await getActivityDetail(params.id, request.signal), error: false };
  } catch {
    return { activity: null, error: true };
  }
}

export default function ActivityDetail({ loaderData }: Route.ComponentProps) {
  const { activity, error } = loaderData;
  const [searchParams] = useSearchParams();
  const revalidator = useRevalidator();
  const date = searchParams.get("date");
  const occurrence = date
    ? activity?.occurrences.find((entry) => entry.date === date)
    : activity?.occurrences[0];
  const returnDate = occurrence?.date ?? date;
  const listPath = returnDate && /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(returnDate)
    ? "/check?month=" + returnDate.slice(0, 7)
    : "/check";
  const backLink = useAppLink(listPath);

  if (!activity || !occurrence) {
    return (
      <main className="page-shell detail-page">
        <TCard className="surface-card detail-card">
          <TCardTitle as="h1" className="detail-title">
            {error ? "活動詳細を読み込めませんでした" : activity ? "開催日が見つかりません" : "活動が見つかりません"}
          </TCardTitle>
          {error && (
            <TButton type="button" tone="neutral-0" disabled={revalidator.state === "loading"}
              onClick={() => void revalidator.revalidate()}>再試行</TButton>
          )}
          <TLink {...backLink}>一覧に戻る</TLink>
        </TCard>
      </main>
    );
  }

  const isEvent = activity.kind === "event";
  const location = locationLabel(activity);
  const showEventDates = isEvent && activity.occurrences.every((entry) => !entry.starts_at && !entry.ends_at);
  const officialUrl = activity.official_event_url;
  const calendarUrl = activity.google_calendar?.event_url;

  return (
    <main className="page-shell detail-page" aria-labelledby="detail-title">
      <TCard as="article" className="surface-card detail-card">
        <div className="detail-heading">
          <TCardTitle as="h1" id="detail-title" className="detail-title">
            {isEvent ? activity.title : "活動詳細"}
          </TCardTitle>
          <TLinkButton {...backLink} size="sm" tone="neutral-0" weight="bold" className="compact-action detail-close">
            閉じる
          </TLinkButton>
        </div>
        {showEventDates ? (
          <ul className="detail-event-dates" aria-label="開催日程">
            {eventDateLabels(activity.occurrences.map((entry) => entry.date)).map((label) => (
              <li key={label}>{label}</li>
            ))}
          </ul>
        ) : (
          <div className="detail-date">
            <time dateTime={occurrence.date}>{makeDate(occurrence.date)}</time>
            {occurrence.starts_at && (
              <span>{japanTime(occurrence.starts_at)}{occurrence.ends_at && "〜" + japanTime(occurrence.ends_at)}</span>
            )}
          </div>
        )}
        {location && <TText className="detail-location" as="p" weight="bold">{location}</TText>}
        {!isEvent && (activity.status === "completed" || occurrence.date < japanDateKey(new Date())) && (
          <p className="status-label">終了</p>
        )}
        {activity.description && (
          <section className="detail-section">
            <h2>{isEvent ? "イベント内容" : "活動内容"}</h2>
            <TText as="p" tone="muted">{activity.description}</TText>
          </section>
        )}
        {activity.participant_note && (
          <section className="detail-section">
            <h2>{isEvent ? "イベントの案内" : "当日の案内"}</h2>
            <TText as="p" tone="muted">{activity.participant_note}</TText>
          </section>
        )}
        {(officialUrl || calendarUrl) && (
          <section className="detail-section">
            <h2>関連リンク</h2>
            <ul>
              {officialUrl && <li><TLink href={officialUrl} target="_blank" rel="noopener noreferrer">公式サイト</TLink></li>}
              {calendarUrl && <li><TLink href={calendarUrl} target="_blank" rel="noopener noreferrer">共有 Google カレンダー</TLink></li>}
            </ul>
          </section>
        )}
        <DeleteActivityButton activity={activity} listPath={listPath} />
      </TCard>
    </main>
  );
}
