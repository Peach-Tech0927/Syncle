import { useId, useRef, useState, type FormEvent } from "react";
import { TButton, TCard, TCardTitle } from "tokiwagi-ui/react";
import {
  formatDateTime,
  monthLabel,
  SchedulingApiError,
  schedulingRequest,
  type Cycle,
  type CycleEnvelope,
  type CycleSetup,
  type DraftCandidate,
} from "./scheduling";
import "./StartConfirmation.css";

type StartConfirmationProps = {
  setup: CycleSetup;
  candidates: DraftCandidate[];
  onBack: () => void;
  onStarted: (cycle: Cycle) => void;
  onConflict: () => void;
};

const candidateDate = new Intl.DateTimeFormat("ja-JP", {
  timeZone: "Asia/Tokyo",
  month: "long",
  day: "numeric",
  weekday: "short",
});

function startError(failure: unknown) {
  if (failure instanceof SchedulingApiError) {
    if (failure.code === "answers_closed") return "この月の回答締切を過ぎたため、受付を開始できません。";
    if (failure.status === 422) return "入力に戻り、候補日と開始・終了時刻を確認してください。";
    if (failure.status === 401) return "ログインの有効期限が切れました。ページを開き直してログインしてください。";
    if (failure.status === 403) return "回答受付を開始する権限がありません。";
  }
  return "回答受付を開始できませんでした。もう一度お試しください。";
}

export default function StartConfirmation({
  setup,
  candidates,
  onBack,
  onStarted,
  onConflict,
}: StartConfirmationProps) {
  const titleId = useId();
  const idempotencyKey = useRef<string | null>(null);
  const requestInProgress = useRef(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  async function startReception(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (requestInProgress.current) return;

    requestInProgress.current = true;
    setSubmitting(true);
    setError("");

    try {
      idempotencyKey.current ??= crypto.randomUUID();
      const { cycle } = await schedulingRequest<CycleEnvelope>("/api/scheduling", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey.current,
        },
        body: JSON.stringify({
          kind: "activity",
          target_month: setup.target_month,
          candidates: candidates.map(({ date, start, end }) => ({
            starts_at: `${date}T${start}:00+09:00`,
            ends_at: `${date}T${end}:00+09:00`,
          })),
        }),
      });
      onStarted(cycle);
    } catch (failure) {
      if (failure instanceof SchedulingApiError && failure.code === "cycle_already_exists") {
        onConflict();
      } else {
        setError(startError(failure));
      }
    } finally {
      requestInProgress.current = false;
      setSubmitting(false);
    }
  }

  return (
    <TCard as="section" className="scheduling-confirmation" aria-labelledby={titleId}>
      <TCardTitle as="h3" id={titleId}>回答受付を開始しますか？</TCardTitle>
      <p className="scheduling-muted">開始後は対象月・候補日・時間が固定されます。</p>
      <dl className="scheduling-confirmation__summary">
        <div>
          <dt>対象月</dt>
          <dd>{monthLabel(setup.target_month)}</dd>
        </div>
      </dl>
      <ul className="scheduling-confirmation__candidates" aria-label="候補日時">
        {candidates.map(({ date, start, end }) => (
          <li key={date}>
            <time dateTime={date}>{candidateDate.format(new Date(`${date}T00:00:00+09:00`))}</time>
            <span>{start}〜{end}</span>
          </li>
        ))}
      </ul>
      <dl className="scheduling-confirmation__summary">
        <div>
          <dt>回答締切</dt>
          <dd><time dateTime={setup.answer_deadline_at}>{formatDateTime(setup.answer_deadline_at)}</time></dd>
        </div>
      </dl>
      <form className="scheduling-stack" onSubmit={startReception}>
        <div className="scheduling-actions">
          <TButton type="button" tone="neutral-0" weight="bold" disabled={submitting} onClick={onBack}>
            入力に戻る
          </TButton>
          <TButton type="submit" tone="rose" weight="bold" disabled={submitting}>
            {submitting ? "受付開始中…" : "回答受付を開始"}
          </TButton>
        </div>
        {error && <p className="scheduling-error" role="alert">{error}</p>}
      </form>
    </TCard>
  );
}
