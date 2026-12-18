import { useSearchParams } from "react-router";
import { WeekdayCalendar } from "../components/WeekdayCalendar";
import { WeekendEvent } from "../components/WeekendEvent";

export default function Check() {
  const [searchParams, setSearchParams] = useSearchParams();
  const now = new Date();
  const thisMonth = `${now.getFullYear()}-${now.getMonth() + 1}`;
  const monthParam = searchParams.get("month");
  const m = Number(monthParam?.split("-")[1]);
  const month =
    monthParam && /^\d{4}-\d{1,2}$/.test(monthParam) && 1 <= m && m <= 12
      ? monthParam
      : thisMonth;
  const [year, mon] = month.split("-");
  const next = new Date(Number(year), Number(mon));
  const nextMonth = `${next.getFullYear()}-${next.getMonth() + 1}`;
  const pre = new Date(Number(year), Number(mon) - 2);
  const preMonth = `${pre.getFullYear()}-${pre.getMonth() + 1}`;

  return (
    <>
      <div style={{ display: "flex" }}>
        <p style={{ fontSize: "20px", fontWeight: "bold" }}>
          {year}年{mon}月
        </p>
        <div
          style={{
            display: "flex",
            marginLeft: "auto",
            gap: 20,
            marginTop: "20px",
          }}
        >
          <button
            onClick={() => setSearchParams({ month: preMonth })}
            style={{ width: "44px", height: "44px" }}
          >
            ＜
          </button>
          <button
            onClick={() => setSearchParams({ month: nextMonth })}
            style={{ width: "44px", height: "44px" }}
          >
            ＞
          </button>
        </div>
      </div>
      <hr style={{ border: "none", borderTop: "1px solid #ddd" }} />
      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          gap: "16px",
          alignItems: "flex-start",
        }}
      >
        <div
          style={{
            flex: "3 1 600px",
            border: "1px solid #E3E3E6",
            borderRadius: "10px",
          }}
        >
          <WeekdayCalendar year={Number(year)} month={Number(mon)} />
        </div>
        <div
          style={{
            flex: "1 1 200px",
            border: "1px solid #E3E3E6",
            borderRadius: "10px",
            padding: "12px",
          }}
        >
          <WeekendEvent year={Number(year)} month={Number(mon)} />
        </div>
      </div>
    </>
  );
}
