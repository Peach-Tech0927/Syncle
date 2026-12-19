import { useId, useRef, useState, type FormEvent } from "react";
import { TButton, TCard, TCardTitle } from "tokiwagi-ui/react";
import {
  formatCandidateTime,
  formatDateTime,
  SchedulingApiError,
  schedulingRequest,
  type Cycle,
  type SavedResponse,
} from "./scheduling";
import "./ResponseForm.css";

type Answer = "available" | "unavailable";

const answerOptions = [
  { value: "available", label: "参加可" },
  { value: "unavailable", label: "参加不可" },
] as const;

type ResponseFormProps = {
  cycle: Cycle;
  onSaved: (response: SavedResponse) => void;
  onClosed: () => void;
};

export default function ResponseForm({ cycle, onSaved, onClosed }: ResponseFormProps) {
  const titleId = useId();
  const requestInProgress = useRef(false);
  const [answers, setAnswers] = useState(() => {
    const initial = new Map<string, Answer>();
    if (cycle.my_response) {
      const available = new Set(cycle.my_response.available_candidate_ids);
      for (const { id } of cycle.candidates) {
        initial.set(id, available.has(id) ? "available" : "unavailable");
      }
    }
    return initial;
  });
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const allAnswered = cycle.candidates.length > 0 &&
    cycle.candidates.every(({ id }) => answers.has(id));

  function markRemainingUnavailable() {
    setAnswers((previous) => {
      const next = new Map(previous);
      for (const { id } of cycle.candidates) {
        if (!next.has(id)) next.set(id, "unavailable");
      }
      return next;
    });
    setSaved(false);
    setError("");
  }

  async function saveResponse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!allAnswered || requestInProgress.current) return;
    requestInProgress.current = true;
    setSaving(true);
    setSaved(false);
    setError("");

    try {
      const availableCandidateIds = cycle.candidates
        .filter(({ id }) => answers.get(id) === "available")
        .map(({ id }) => id);
      const response = await schedulingRequest<SavedResponse>(
        "/api/scheduling/" + encodeURIComponent(cycle.id) + "/my-response",
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ available_candidate_ids: availableCandidateIds }),
        },
      );
      onSaved(response);
      setSaved(true);
    } catch (failure) {
      if (failure instanceof SchedulingApiError && failure.status === 409) {
        onClosed();
      } else if (failure instanceof SchedulingApiError && failure.status === 403) {
        setError("この調整回に回答する権限がありません。");
      } else if (failure instanceof SchedulingApiError && failure.status === 401) {
        setError("ログインの有効期限が切れました。ページを開き直してログインしてください。");
      } else {
        setError("回答を保存できませんでした。もう一度お試しください。");
      }
    } finally {
      requestInProgress.current = false;
      setSaving(false);
    }
  }

  return (
    <TCard as="section" className="scheduling-card scheduling-response" aria-labelledby={titleId}>
      <div className="scheduling-response__header">
        <TCardTitle as="h2" id={titleId}>{cycle.title}</TCardTitle>
        <span className="scheduling-response__badge">回答受付中</span>
      </div>
      <p className="scheduling-response__lock">
        <img src="/scheduling-icons/response-lock.svg" alt="" />
        候補日・時間は固定済み
      </p>
      <form className="scheduling-response__form" onSubmit={saveResponse}>
        <p>各候補日の参加可否を選んでください。</p>
        <p className="scheduling-muted" aria-live="polite">
          {cycle.progress.total}人中 {cycle.progress.submitted}人が回答済み
        </p>
        {cycle.my_response && (
          <p className="scheduling-muted">
            前回の回答 <time dateTime={cycle.my_response.submitted_at}>
              {formatDateTime(cycle.my_response.submitted_at)}
            </time>
          </p>
        )}
        <ul className="scheduling-response__candidates">
          {cycle.candidates.map((candidate, index) => {
            const dateLabel = formatCandidateTime(candidate);
            const candidateLabelId = titleId + "-" + index;
            return (
              <li className="scheduling-response__candidate" key={candidate.id}>
                <span id={candidateLabelId}>{dateLabel}</span>
                <fieldset
                  aria-labelledby={candidateLabelId}
                  className="scheduling-response__options"
                  disabled={saving}
                >
                  {answerOptions.map(({ value, label }) => (
                    <label className="scheduling-response__option" key={value}>
                      <input
                        type="radio"
                        name={candidateLabelId}
                        value={value}
                        checked={answers.get(candidate.id) === value}
                        onChange={() => {
                          setAnswers((previous) => new Map(previous).set(candidate.id, value));
                          setSaved(false);
                          setError("");
                        }}
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </fieldset>
              </li>
            );
          })}
        </ul>
        <div className="scheduling-response__actions">
          <TButton
            type="button"
            tone="neutral-0"
            disabled={saving || allAnswered || cycle.candidates.length === 0}
            onClick={markRemainingUnavailable}
          >
            未回答を参加不可にする
          </TButton>
          <TButton type="submit" tone="rose" disabled={!allAnswered || saving}>
            {saving ? "保存中…" : "回答を保存"}
          </TButton>
        </div>
        {error && <p className="scheduling-error" role="alert">{error}</p>}
        {saved && <p className="scheduling-response__saved" role="status">回答を保存しました。</p>}
      </form>
    </TCard>
  );
}
