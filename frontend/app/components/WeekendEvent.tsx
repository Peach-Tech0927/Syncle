import { TCard, TCardActionArea, TCardTitle, TText } from "tokiwagi-ui/react";
import { activityOccurrences, activities } from "../mock";
import { calendarDate, eventDateLabels } from "../utils/date";
import { useAppLink } from "../utils/navigation";

function EventCard({ title, dates, to }: { title: string; dates: string[]; to: string }) {
  const link = useAppLink(to);

  return (
    <TCard as="article" className="surface-card event-card">
      <TCardActionArea {...link} className="event-link">
        <TCardTitle as="h3" className="event-title">{title}</TCardTitle>
        <div className="event-dates">
          {eventDateLabels(dates).map((label) => <TText as="p" key={label} tone="muted">{label}</TText>)}
        </div>
      </TCardActionArea>
    </TCard>
  );
}

export function WeekendEvent({ month }: { month: string }) {
  const weekendOccurrences = activityOccurrences.filter((occurrence) => {
    if (!occurrence.local_date.startsWith(`${month}-`)) return false;
    const [year, occurrenceMonth, day] = occurrence.local_date.split("-").map(Number);
    return [0, 6].includes(calendarDate(year, occurrenceMonth, day).getDay());
  });
  const weekendActivities = activities.filter((activity) =>
    weekendOccurrences.some((occurrence) => activity.id === occurrence.activity_id),
  );

  return (
    <TCard as="section" className="surface-card weekend-panel" aria-labelledby="weekend-title">
      <TCardTitle as="h2" id="weekend-title" className="panel-title">イベント</TCardTitle>
      {weekendActivities.length === 0 && (
        <TText as="p" size="sm" tone="muted">今月の土日の活動はありません。</TText>
      )}
      {weekendActivities.map((activity) => {
        const dates = activityOccurrences
          .filter((occurrence) => occurrence.activity_id === activity.id)
          .map((occurrence) => occurrence.local_date);
        const [date] = weekendOccurrences
          .filter((occurrence) => occurrence.activity_id === activity.id)
          .map((occurrence) => occurrence.local_date)
          .sort();

        return (
          <EventCard
            key={activity.id}
            title={activity.title}
            dates={dates}
            to={`/activities/${activity.id}?date=${date}`}
          />
        );
      })}
    </TCard>
  );
}
