import { useParams } from "react-router";
import { activities, activityOccurrences } from "../mock";

const youbi = ["日", "月", "火", "水", "木", "金", "土"];

function makeDate(date: string) {
  const [year, month, day] = date.split("-").map((p) => Number(p));
  const datedata = new Date(year, month - 1, day);
  const youbiData = youbi[datedata.getDay()];
  return `${year}年${month}月${day}日（${youbiData}）`;
}

export default function ActivityDetail() {
  const { id } = useParams();
  const activity = activities.find((a) => a.id === id);

  if (!activity) {
    return <p>活動が見つかりません</p>;
  }

  const occurrences = activityOccurrences.filter(
    (o) => o.activity_id === activity.id,
  );

  return (
    <>
      <p> {activity.title}</p>
      <p>
        {activity.location_json &&
          `${activity.location_json.building}${activity.location_json.room}`}
      </p>
      <ul>
        {occurrences.map((o) => (
          <li key={o.id}>
            {makeDate(o.local_date)}
            <br />
            {o.starts_at && `${o.starts_at}～${o.ends_at ?? ""}`}
          </li>
        ))}
      </ul>
    </>
  );
}
