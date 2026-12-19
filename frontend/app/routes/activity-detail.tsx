import { useParams, useSearchParams } from "react-router";
import { TCard, TCardTitle, TLink, TLinkButton, TText } from "tokiwagi-ui/react";
import { activities, activityOccurrences } from "../mock";
import { eventDateLabels, localDateKey, makeDate } from "../utils/date";
import { useAppLink } from "../utils/navigation";

export default function ActivityDetail() {
  const { id } = useParams();
  const [searchParams] = useSearchParams();
  const date = searchParams.get("date");
  const activity = activities.find((entry) => entry.id === id);
  const occurrence = activityOccurrences.find(
    (entry) => entry.activity_id === activity?.id && entry.local_date === date,
  );
  const backLink = useAppLink(occurrence ? `/check?month=${occurrence.local_date.slice(0, 7)}` : "/check");

  if (!activity || !occurrence) {
    return (
      <main className="page-shell detail-page">
        <TCard className="surface-card detail-card">
          <TCardTitle as="h1" className="detail-title">
            {activity ? "開催日が見つかりません" : "活動が見つかりません"}
          </TCardTitle>
          <TLink {...backLink}>一覧に戻る</TLink>
        </TCard>
      </main>
    );
  }

  const isEvent = activity.kind === "event";
  const location = activity.location_json;
  const eventOccurrences = isEvent ? activityOccurrences.filter((entry) => entry.activity_id === activity.id) : [];
  const showEventDates = isEvent && eventOccurrences.every((entry) => !entry.starts_at && !entry.ends_at);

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
            {eventDateLabels(eventOccurrences.map((entry) => entry.local_date)).map((label) => (
              <li key={label}>{label}</li>
            ))}
          </ul>
        ) : (
          <div className="detail-date">
            <time dateTime={occurrence.local_date}>{makeDate(occurrence.local_date)}</time>
            {occurrence.starts_at && (
              <span>{occurrence.starts_at}{occurrence.ends_at && `〜${occurrence.ends_at}`}</span>
            )}
          </div>
        )}
        {location && <TText className="detail-location" as="p" weight="bold">{location.building}{location.room}</TText>}
        {!isEvent && occurrence.local_date < localDateKey(new Date()) && <p className="status-label">終了</p>}
        {activity.notice && (
          <section className="detail-section">
            <h2>{isEvent ? "イベントの案内" : "当日の案内"}</h2>
            <TText as="p" tone="muted">{activity.notice}</TText>
          </section>
        )}
        {activity.links.length > 0 && (
          <section className="detail-section">
            <h2>関連リンク</h2>
            <ul>
              {activity.links.map((link) => (
                <li key={link.url}><TLink href={link.url} target="_blank" rel="noopener noreferrer">{link.label}</TLink></li>
              ))}
            </ul>
          </section>
        )}
      </TCard>
    </main>
  );
}
