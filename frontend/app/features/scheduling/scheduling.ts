import { organizerFetch } from "../../utils/organizer";

export type CycleStatus = "collecting" | "processing" | "aggregated" | "no_match";

export type CycleSummary = {
  id: string;
  kind: "activity";
  title: string;
  status: CycleStatus;
};

export type CycleList = { month: string; cycles: CycleSummary[] };

export type CycleSetup = {
  kind: "activity";
  target_month: string;
  time_zone: "Asia/Tokyo";
  answer_deadline_at: string;
  decision_deadline_at: string;
  existing_cycle_id: string | null;
};

export type DraftCandidate = { date: string; start: string; end: string };
export type CandidateTimes = { starts_at: string; ends_at: string };
export type Candidate = CandidateTimes & { id: string };
export type Progress = { submitted: number; total: number };
export type MyResponse = { submitted_at: string; available_candidate_ids: string[] };
export type SavedResponse = { my_response: MyResponse; progress: Progress };

export type Cycle = CycleSummary & {
  target_month: string;
  answer_deadline_at: string;
  decision_deadline_at: string;
  candidates: Candidate[];
  my_response: MyResponse | null;
  progress: Progress;
  result: { eligible_candidate_ids: string[] } | { reason: "no_eligible_candidate" } | null;
};

export type CycleEnvelope = { cycle: Cycle };

export class SchedulingApiError extends Error {
  constructor(readonly status: number, readonly code?: string, message?: string) {
    super(message ?? `日程調整の通信に失敗しました (${status})`);
  }
}

export async function schedulingRequest<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await organizerFetch(path, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null) as {
      error?: { code?: string; message?: string };
    } | null;
    throw new SchedulingApiError(response.status, body?.error?.code, body?.error?.message);
  }
  return response.json() as Promise<T>;
}

const timeZone = "Asia/Tokyo";
const monthFormatter = new Intl.DateTimeFormat("sv-SE", {
  timeZone, year: "numeric", month: "2-digit",
});
const dateFormatter = new Intl.DateTimeFormat("ja-JP", {
  timeZone, year: "numeric", month: "long", day: "numeric", weekday: "short",
});
const timeFormatter = new Intl.DateTimeFormat("ja-JP", {
  timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

export function isSchedulingMonth(value: string | null): value is string {
  return value !== null && /^[0-9]{4}-(0[1-9]|1[0-2])$/.test(value)
    && !value.startsWith("0000") && value !== "0001-01";
}

export function currentMonth() {
  return monthFormatter.format(new Date());
}

export function shiftMonth(month: string, amount: number) {
  const [year, monthNumber] = month.split("-").map(Number);
  const date = new Date(`${month}-01T00:00:00Z`);
  date.setUTCFullYear(year, monthNumber - 1 + amount);
  return date.toISOString().slice(0, 7);
}

export function monthLabel(month: string) {
  const [year, monthNumber] = month.split("-").map(Number);
  return `${year}年${monthNumber}月`;
}

export function formatDateTime(iso: string) {
  const date = new Date(iso);
  return `${dateFormatter.format(date)} ${timeFormatter.format(date)}`;
}

export function formatCandidateTime({ starts_at, ends_at }: CandidateTimes) {
  return `${formatDateTime(starts_at)}〜${timeFormatter.format(new Date(ends_at))}`;
}
