import { useParams, useSearchParams, Link } from "react-router";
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
  const [searchParams] = useSearchParams();
  const date = searchParams.get("date");
  const activity = activities.find((a) => a.id === id);

  if (!activity) {
    return (
      <>
        <p>活動が見つかりません</p>
        <Link to="/check">一覧に戻る</Link>
      </>
    );
  }

  const occurrence = activityOccurrences.find(
    (o) => o.activity_id === activity.id && o.local_date === date,
  );

  if (!occurrence) {
    return (
      <>
        <p>開催日が見つかりません</p>
        <Link to="/check">一覧に戻る</Link>
      </>
    );
  }
  const month = occurrence.local_date.slice(0, 7);

  return (
    <>
      <p>{activity.title}</p>
      <p>
        {activity.location_json &&
          `${activity.location_json.building}${activity.location_json.room}`}
      </p>
      <p>
        {makeDate(occurrence.local_date)}
        <br />
        {occurrence.starts_at &&
          `${occurrence.starts_at}～${occurrence.ends_at ?? ""}`}
      </p>
      {activity.notice && (
        <>
          <p>当日の案内</p>
          <p>{activity.notice}</p>
        </>
      )}
      <Link to={`/check?month=${month}`}>閉じる</Link>
    </>
  );
}
