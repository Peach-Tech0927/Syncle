import { useSearchParams } from "react-router";

export default function Check() {
  const [searchParams, setSearchParams] = useSearchParams();
  const now = new Date();
  const thisMonth = `${now.getFullYear()}-${now.getMonth() + 1}`;
  const monthParam = searchParams.get("month");
  const month =
    monthParam && /^\d{4}-\d{1,2}$/.test(monthParam) ? monthParam : thisMonth;
  const [year, mon] = month.split("-");
  const next = new Date(Number(year), Number(mon));
  const nextMonth = `${next.getFullYear()}-${next.getMonth() + 1}`;
  const pre = new Date(Number(year), Number(mon));
  const preMonth = `${pre.getFullYear()}-${pre.getMonth() - 1}`;

  return (
    <>
      <h1>活動を見る</h1>
      <p>
        {year}年{mon}月
      </p>
      <button onClick={() => setSearchParams({ month: nextMonth })}>
        次の月
      </button>
      <button onClick={() => setSearchParams({ month: preMonth })}>
        前の月
      </button>
    </>
  );
}
