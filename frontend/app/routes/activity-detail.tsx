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
    <div
      style={{
        border: "3px solid #e3e3e6",
        borderRadius: "16px",
        padding: "32px",
      }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
        }}
      >
        <h1 style={{ fontSize: "24px", margin: "0px" }}>{activity.title}</h1>
        <Link
          to={`/check?month=${month}`}
          style={{
            border: "2px solid #e3e3e6",
            borderRadius: "999px",
            padding: "8px 20px",
            textDecoration: "none",
            color: "inherit",
          }}
        >
          閉じる
        </Link>
      </div>
      <p>
        {makeDate(occurrence.local_date)}
        <span style={{ marginLeft: "1.0em" }}>
          {occurrence.starts_at &&
            `${occurrence.starts_at}～${occurrence.ends_at ?? ""}`}
        </span>
      </p>
      <p style={{ fontWeight: "bold", fontSize: "20px" }}>
        {activity.location_json &&
          `${activity.location_json.building}${activity.location_json.room}`}
      </p>
      {activity.notice && (
        <>
          <p style={{ fontWeight: "bold" }}>当日の案内</p>
          <p>{activity.notice}</p>
        </>
      )}
      {activity.links.length > 0 && (
        <>
          <p style={{ fontWeight: "bold" }}>関連リンク</p>
          <ul>
            {activity.links.map((l) => (
              <li key={l.url}>
                <a href={l.url} target="_blank" rel="noopener noreferrer">
                  {l.label}
                </a>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
