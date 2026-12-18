// 今日から n か月後を "YYYY-MM" で返す
export function monthFromNow(n: number): string {
  const today = new Date();
  const d = new Date(today.getFullYear(), today.getMonth() + n, 1);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  return `${y}-${m}`;
}
