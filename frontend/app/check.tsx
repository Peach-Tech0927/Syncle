import { useSearchParams } from "react-router";

export default function Check() {
  const [searchParams] = useSearchParams();
  const now = new Date();
  const thisMonth = `${now.getFullYear()}-${now.getMonth() + 1}`;
  const monthParam = searchParams.get("month");
  const month =
    monthParam && /^\d{4}-\d{1,2}$/.test(monthParam) ? monthParam : thisMonth;

  return (
    <>
      <h1>活動を見る</h1>
      <p>{month}</p>
    </>
  );
}
