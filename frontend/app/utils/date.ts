const youbi = ["日", "月", "火", "水", "木", "金", "土"];

export function makeDate(date: string) {
  const [year, month, day] = date.split("-").map((p) => Number(p));
  const datedata = new Date(year, month - 1, day);
  const youbiData = youbi[datedata.getDay()];
  return `${year}年${month}月${day}日（${youbiData}）`;
}

export function makeDay(date: string) {
  const [year, month, day] = date.split("-").map((p) => Number(p));
  const datedata = new Date(year, month - 1, day);
  const youbiData = youbi[datedata.getDay()];
  return `${day}日（${youbiData}）`;
}
