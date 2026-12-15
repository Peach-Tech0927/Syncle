type Props = {
  year: number;
  month: number;
};

export function WeekdayCalendar({ year, month }: Props) {
  return (
    <div>
      {year}年{month}月のカレンダー
    </div>
  );
}
