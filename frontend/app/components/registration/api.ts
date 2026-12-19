import { japanDateKey, japanTime, makeDate } from "../../utils/date";
import { organizerFetch } from "../../utils/organizer";

export type RegistrationCandidate = {
  cycle_id: string;
  candidate_id: string;
  title: string;
  starts_at: string;
  ends_at: string;
  available_count: number;
  registration_status: "unregistered" | "registered";
  activity_id: string | null;
};

type RegistrationContent = {
  title: string;
  register_google_calendar: boolean;
  description?: string | null;
  participant_note?: string | null;
};

export type ActivityRegistrationInput = RegistrationContent & {
  kind: "activity";
  cycle_id: string;
  candidate_id: string;
  location: { venue: string; room: string };
};

export type EventRegistrationInput = RegistrationContent & {
  kind: "event";
  location?: { type: "external_venue"; venue: string } | null;
  occurrences: { date: string; starts_at: string | null; ends_at: string | null }[];
  official_event_url?: string | null;
};

export class RegistrationError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly activityId?: string,
  ) {
    super(message);
    this.name = "RegistrationError";
  }
}

async function registrationRequest<T>(path: string, init: RequestInit): Promise<T> {
  const response = await organizerFetch(path, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new RegistrationError(
      response.status,
      body?.error?.code ?? "request_failed",
      body?.error?.message ?? "通信に失敗しました。時間をおいて再試行してください。",
      body?.error?.activity_id,
    );
  }
  return response.json();
}

export async function listRegistrationCandidates(month: string, signal?: AbortSignal) {
  const { items } = await registrationRequest<{ items: RegistrationCandidate[] }>(
    "/api/organizer/activity-candidates?" + new URLSearchParams({ month }),
    { signal },
  );
  return items;
}

export function publishRegistration(
  input: ActivityRegistrationInput | EventRegistrationInput,
  idempotencyKey: string,
) {
  return registrationRequest<{ id: string }>("/api/organizer/activities", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(input),
  });
}

// 削除済みの予定（404）は、目的の状態になっているため成功として扱う。
export async function deleteActivity(activityId: string) {
  const response = await organizerFetch("/api/organizer/activities/" + encodeURIComponent(activityId), {
    method: "DELETE",
  });
  if (response.ok || response.status === 404) return;
  const body = await response.json().catch(() => null);
  const message = response.status === 401
    ? "ログインの有効期限が切れました。運営ページでログインし直してください。"
    : body?.error?.message ?? "削除できませんでした。時間をおいて再試行してください。";
  throw new RegistrationError(response.status, body?.error?.code ?? "request_failed", message);
}

export function candidateKey(candidate: RegistrationCandidate) {
  return JSON.stringify([candidate.cycle_id, candidate.candidate_id]);
}

export function registrationDate(timestamp: string) {
  return japanDateKey(new Date(timestamp));
}

export function candidateLabel(candidate: RegistrationCandidate) {
  return makeDate(registrationDate(candidate.starts_at)) + " "
    + japanTime(candidate.starts_at) + "〜" + japanTime(candidate.ends_at);
}
