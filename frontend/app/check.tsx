import { useSearchParams } from "react-router";

export default function Check() {
  const [searchParams] = useSearchParams();
  const now = new Date();
  const month = searchParams.get("month") ?? now.getMonth() + 1;

  return (
    <>
      <h1>活動を見る</h1>
      <p>{month}</p>
    </>
  );
}
