// 今日から n か月後を "YYYY-MM" で返す
export function monthFromNow(n: number): string {
  const today = new Date();
  const d = new Date(today.getFullYear(), today.getMonth() + n, 1);
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  return `${y}-${m}`;
}

// 日本時間で締め切りを示す
export function formatDeadline(iso: string): string {
  return new Intl.DateTimeFormat("ja-JP", {
    timeZone: "Asia/Tokyo",
    year: "numeric",
    month: "long",
    day: "numeric",
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}
