import { useParams } from "react-router";
import { activities } from "../mock";

export default function ActivityDetail() {
  const { id } = useParams();
  const activity = activities.find((a) => a.id == id);
  return <p>{activity ? activity.title : "見つからない"}</p>;
}
