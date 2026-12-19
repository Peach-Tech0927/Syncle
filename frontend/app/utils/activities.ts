import { calendarDate, japanDateKey } from "./date";

export type Occurrence = {
  date: string;
  starts_at: string | null;
  ends_at: string | null;
};

type Location = { type?: "classroom"; venue: string; room: string }
  | { type: "external_venue"; venue: string };

export type Activity = {
  id: string;
  kind: "activity" | "event";
  title: string;
  status: "confirmed" | "completed";
  location: Location | null;
  occurrences: Occurrence[];
};

export type ActivityDetail = Activity & {
  description: string | null;
  participant_note: string | null;
  official_event_url: string | null;
  google_calendar: { event_url: string | null } | null;
};

export type ActivityList = {
  items: Activity[];
  notes: CalendarNote[];
};

// category が school の注記は学校関係の予定（祝日授業日など）。description は祝日名などの補足。
export type CalendarNote = { date: string; label: string; category?: "school"; description?: string };

export function activityMonth(value: string | null) {
  const match = /^([0-9]{4})-(0?[1-9]|1[0-2])$/.exec(value ?? "");
  if (!match || match[1] === "0000") return japanDateKey(new Date()).slice(0, 7);
  return match[1] + "-" + match[2].padStart(2, "0");
}

export function isWeekend(date: string) {
  const [year, month, day] = date.split("-").map(Number);
  return [0, 6].includes(calendarDate(year, month, day).getDay());
}

export function locationLabel(activity: Activity) {
  const { location } = activity;
  if (!location) return null;
  return location.type === "external_venue" ? location.venue : location.venue + "号館" + location.room + "号室";
}

export async function getActivityList(month: string, signal: AbortSignal): Promise<ActivityList> {
  const response = await fetch("/api/activities?" + new URLSearchParams({ month }), { cache: "no-store", signal });
  if (!response.ok) throw new Error("活動一覧を読み込めませんでした。");
  return response.json();
}

export async function getActivityDetail(id: string, signal: AbortSignal): Promise<ActivityDetail | null> {
  const response = await fetch("/api/activities/" + encodeURIComponent(id), { cache: "no-store", signal });
  if (response.status === 404) return null;
  if (!response.ok) throw new Error("活動詳細を読み込めませんでした。");
  return response.json();
}
