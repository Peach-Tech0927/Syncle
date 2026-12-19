import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { TButton, TCard, TCardTitle, TLinkButton } from "tokiwagi-ui/react";
import { useAppLink } from "../../utils/navigation";
import { RegistrationActions } from "./RegistrationActions";
import {
  candidateKey,
  candidateLabel,
  publishRegistration,
  registrationDate,
  RegistrationError,
  type ActivityRegistrationInput,
  type RegistrationCandidate,
} from "./api";

type Props = {
  candidates: RegistrationCandidate[];
  onRegistered: (candidate: RegistrationCandidate, activityId: string) => void;
  onSelectionLockChange?: (locked: boolean) => void;
};

type Draft = {
  venue: string;
  room: string;
  description: string;
  participantNote: string;
  registerGoogleCalendar: boolean;
};

type Result =
  | { kind: "published" | "already-registered"; activityId: string }
  | { kind: "failed"; message: string };

type Attempt = {
  candidate: RegistrationCandidate;
  input: ActivityRegistrationInput;
  key: string;
  result: Result | null;
};

type Step =
  | { kind: "edit" }
  | { kind: "confirm" | "results"; attempts: Attempt[] };

const emptyDraft = { venue: "", room: "", description: "", participantNote: "", registerGoogleCalendar: true };

function readDraft(form: HTMLFormElement): Draft {
  const values = new FormData(form);
  return {
    venue: String(values.get("venue") ?? "").trim(),
    room: String(values.get("room") ?? "").trim(),
    description: String(values.get("description") ?? "").trim(),
    participantNote: String(values.get("participantNote") ?? "").trim(),
    registerGoogleCalendar: values.has("register_google_calendar"),
  };
}

async function publishAttempt(attempt: Attempt): Promise<Result> {
  try {
    const activity = await publishRegistration(attempt.input, attempt.key);
    return { kind: "published", activityId: activity.id };
  } catch (error) {
    if (error instanceof RegistrationError) {
      if (error.status === 409 && error.code === "candidate_already_registered" && error.activityId) {
        return { kind: "already-registered", activityId: error.activityId };
      }
      return { kind: "failed", message: error.message };
    }
    return { kind: "failed", message: "通信に失敗しました。時間をおいて再試行してください。" };
  }
}

function resultLabel(result: Result | null): string {
  switch (result?.kind) {
    case "published":
      return "登録しました";
    case "already-registered":
      return "すでに登録されています";
    case "failed":
      return `登録できませんでした。 ${result.message}`;
    default:
      return "";
  }
}

export function ActivityRegistration({ candidates, onRegistered, onSelectionLockChange }: Props) {
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [step, setStep] = useState<Step>({ kind: "edit" });
  const [submitting, setSubmitting] = useState(false);
  const inFlight = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const headingId = useId();
  const listMonth =
    step.kind === "results"
      ? registrationDate(step.attempts[0].candidate.starts_at).slice(0, 7)
      : null;
  const listLink = useAppLink(
    listMonth ? `/check?month=${listMonth}` : "/check",
  );

  useEffect(() => {
    if (step.kind !== "edit" && heading.current?.getClientRects().length) {
      heading.current.focus();
    }
  }, [step]);

  function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!candidates.length) return;

    const current = readDraft(event.currentTarget);
    const attempts = candidates.map((candidate): Attempt => ({
      candidate,
      input: {
        kind: "activity",
        cycle_id: candidate.cycle_id,
        candidate_id: candidate.candidate_id,
        title: candidate.title,
        location: { venue: current.venue, room: current.room },
        description: current.description || null,
        participant_note: current.participantNote || null,
        register_google_calendar: current.registerGoogleCalendar,
      },
      key: crypto.randomUUID(),
      result: null,
    }));

    setDraft(current);
    onSelectionLockChange?.(true);
    setStep({ kind: "confirm", attempts });
  }

  function edit(clearDraft = false) {
    if (inFlight.current) return;
    if (clearDraft) setDraft(emptyDraft);
    onSelectionLockChange?.(false);
    setStep({ kind: "edit" });
  }

  async function publish() {
    if (step.kind === "edit" || inFlight.current) return;
    inFlight.current = true;
    setSubmitting(true);
    onSelectionLockChange?.(true);

    try {
      const attempts = await Promise.all(step.attempts.map(async (attempt) => {
        if (attempt.result && attempt.result.kind !== "failed") return attempt;

        const result = await publishAttempt(attempt);
        if (result.kind !== "failed") onRegistered(attempt.candidate, result.activityId);
        return { ...attempt, result };
      }));
      setStep({ kind: "results", attempts });
    } finally {
      inFlight.current = false;
      setSubmitting(false);
      onSelectionLockChange?.(false);
    }
  }

  if (step.kind === "edit") {
    if (!candidates.length) return null;

    return (
      <TCard as="section" className="register-card" aria-labelledby={headingId}>
        <div className="register-heading">
          <TCardTitle as="h2" className="register-card-title" id={headingId}>登録内容</TCardTitle>
          <span className="register-badge">{candidates.length}件選択中</span>
        </div>
        <p className="register-message">選んだ日程に同じ内容を登録します。</p>
        <ul className="register-summary" aria-label="選択した日程">
          {candidates.map((candidate) => (
            <li key={candidateKey(candidate)}>{candidateLabel(candidate)}</li>
          ))}
        </ul>
        <form className="register-form" onSubmit={confirm}>
          <fieldset className="register-fieldset">
            <legend>場所（教室） <span className="register-badge">必須</span></legend>
            <div className="register-field-grid">
              <label className="register-field">
                号館
                <input name="venue" inputMode="numeric" pattern="[0-9]+" placeholder="9" required defaultValue={draft.venue} />
              </label>
              <label className="register-field">
                号室
                <input name="room" inputMode="numeric" pattern="[0-9]+" placeholder="405" required defaultValue={draft.room} />
              </label>
            </div>
          </fieldset>
          <label className="register-field">
            <span>活動内容 <span className="register-badge">任意</span></span>
            <textarea name="description" rows={2} placeholder="例：チーム制作と進捗共有" defaultValue={draft.description} />
          </label>
          <label className="register-field">
            <span>当日の案内 <span className="register-badge">任意</span></span>
            <textarea name="participantNote" rows={2} placeholder="例：ノートPCと充電器を持参" defaultValue={draft.participantNote} />
          </label>
          <RegistrationActions defaultChecked={draft.registerGoogleCalendar} />
        </form>
      </TCard>
    );
  }

  if (step.kind === "confirm") {
    const count = step.attempts.length;
    const submitLabel = count === 1 ? "登録する" : `${count}件をまとめて登録`;
    return (
      <TCard as="section" className="register-card" aria-labelledby={headingId} aria-busy={submitting}>
        <h2 className="register-card-title" id={headingId} tabIndex={-1} ref={heading}>登録内容を確認</h2>
        <div className="register-summary">
          <strong>{count}件の対面活動</strong>
          <ul aria-label="登録する日程">
            {step.attempts.map(({ candidate }) => (
              <li key={candidateKey(candidate)}>{candidateLabel(candidate)}</li>
            ))}
          </ul>
          <p>{draft.venue}号館{draft.room}号室</p>
          {draft.description && <p>活動内容　{draft.description}</p>}
          {draft.participantNote && <p>当日の案内　{draft.participantNote}</p>}
          <p>共有 Google カレンダー　{draft.registerGoogleCalendar ? "登録する" : "登録しない"}</p>
        </div>
        <p className="register-message">登録した日程を活動一覧に掲載します。</p>
        <div className="register-actions">
          <TButton tone="neutral-0" weight="bold" disabled={submitting} onClick={() => edit()}>
            入力に戻る
          </TButton>
          <TButton tone="rose" weight="bold" className="register-primary" disabled={submitting} onClick={publish}>
            {submitting ? "登録中…" : submitLabel}
          </TButton>
        </div>
      </TCard>
    );
  }

  const failures = step.attempts.filter(({ result }) => result?.kind === "failed").length;
  const published = step.attempts.length - failures;

  return (
    <TCard as="section" className="register-card" aria-labelledby={headingId} aria-busy={submitting}>
      <h2 className="register-card-title" id={headingId} tabIndex={-1} ref={heading}>登録結果</h2>
      <p className="register-message" role="status">
        {published}件掲載済み{failures > 0 && `、${failures}件未登録`}
      </p>
      <ul className="register-summary" aria-label="日程ごとの登録結果">
        {step.attempts.map(({ candidate, result }) => (
          <li key={candidateKey(candidate)}>
            <div>{candidateLabel(candidate)}</div>
            <strong>{resultLabel(result)}</strong>
          </li>
        ))}
      </ul>
      <div className="register-actions">
        {published > 0 && (
          <TLinkButton
            {...listLink}
            tone={failures > 0 ? "neutral-0" : "rose"}
            weight="bold"
            className="register-primary"
          >
            活動一覧を開く
          </TLinkButton>
        )}
        <TButton tone="neutral-0" weight="bold" disabled={submitting} onClick={() => edit(failures === 0)}>
          {failures > 0 ? "入力に戻る" : "続けて登録する"}
        </TButton>
        {failures > 0 && (
          <TButton tone="rose" weight="bold" className="register-primary" disabled={submitting} onClick={publish}>
            {submitting ? "再試行中…" : "失敗分を再試行"}
          </TButton>
        )}
      </div>
    </TCard>
  );
}
