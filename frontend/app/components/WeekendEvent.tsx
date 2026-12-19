import { TCard, TCardActionArea, TCardTitle, TText } from "tokiwagi-ui/react";
import { locationLabel, type Activity } from "../utils/activities";
import { eventDateLabels, japanTime } from "../utils/date";
import { useAppLink } from "../utils/navigation";

function EventCard({ activity, date }: { activity: Activity; date: string }) {
  const to = "/activities/" + encodeURIComponent(activity.id) + "?date=" + date;
  const dates = activity.occurrences.map((occurrence) => occurrence.date);
  const occurrence = activity.occurrences.find((occurrence) => occurrence.date === date);
  const classroom = activity.kind === "activity" ? locationLabel(activity) : null;
  const link = useAppLink(to);

  return (
    <TCard as="article" className="surface-card event-card">
      <TCardActionArea {...link} className="event-link">
        <TCardTitle as="h3" className="event-title">{activity.title}</TCardTitle>
        <div className="event-dates">
          {eventDateLabels(dates).map((label) => <TText as="p" key={label} tone="muted">{label}</TText>)}
          {classroom && <TText as="p" weight="bold">{classroom}</TText>}
          {activity.kind === "activity" && occurrence?.starts_at && (
            <TText as="p" tone="muted">
              {japanTime(occurrence.starts_at)}{occurrence.ends_at && "〜" + japanTime(occurrence.ends_at)}
            </TText>
          )}
        </div>
      </TCardActionArea>
    </TCard>
  );
}

export function WeekendEvent({ items }: { items: { activity: Activity; date: string }[] }) {
  return (
    <TCard as="section" className="surface-card weekend-panel" aria-labelledby="weekend-title">
      <TCardTitle as="h2" id="weekend-title" className="panel-title">土日のイベント</TCardTitle>
      {items.length === 0 && (
        <TText as="p" size="sm" tone="muted">今月の土日の活動はありません。</TText>
      )}
      {items.map(({ activity, date }) => <EventCard key={activity.id} activity={activity} date={date} />)}
    </TCard>
  );
}
