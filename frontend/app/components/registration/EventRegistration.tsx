import { useRef, useState, type FormEvent } from "react";
import { TButton, TCard, TLinkButton } from "tokiwagi-ui/react";
import { makeDate } from "../../utils/date";
import { useAppLink } from "../../utils/navigation";
import { RegistrationActions } from "./RegistrationActions";
import { publishRegistration, RegistrationError, type EventRegistrationInput } from "./api";

const dayMilliseconds = 24 * 60 * 60 * 1000;
const earliestDate = "0001-01-01";
const latestDate = "9999-12-31";

type EventDraft = {
  input: EventRegistrationInput;
  firstDate: string;
  lastDate: string;
  hours: string;
  listMonth: string;
};

function readEventDraft(form: HTMLFormElement): EventDraft | string {
  const data = new FormData(form);
  const read = (field: string) => String(data.get(field) ?? "").trim();
  const title = read("title");
  const firstDate = read("start-date");
  const lastDate = read("end-date") || firstDate;
  const startTime = read("start-time");
  const endTime = read("end-time");
  const venue = read("venue");

  if (!title) return "イベント名を入力してください。";
  if (!firstDate) return "開始日を入力してください。";
  if (lastDate < firstDate) return "終了日は開始日以降にしてください。";
  if (Boolean(startTime) !== Boolean(endTime)) return "開始時刻と終了時刻を両方入力してください。";
  if (startTime && startTime >= endTime) return "終了時刻は開始時刻より後にしてください。";

  const first = Date.parse(`${firstDate}T00:00:00Z`);
  const last = Date.parse(`${lastDate}T00:00:00Z`);
  const firstDayOfWeek = new Date(first).getUTCDay();
  const daysUntilWeekend = firstDayOfWeek === 0 ? 0 : 6 - firstDayOfWeek;
  const firstWeekend = first + daysUntilWeekend * dayMilliseconds;
  if (firstWeekend > last) return "開催日には土曜日または日曜日を含めてください。";

  const occurrences: EventRegistrationInput["occurrences"] = [];
  for (let day = first; day <= last; day += dayMilliseconds) {
    const date = new Date(day).toISOString().slice(0, 10);
    occurrences.push({
      date,
      starts_at: startTime ? `${date}T${startTime}:00+09:00` : null,
      ends_at: endTime ? `${date}T${endTime}:00+09:00` : null,
    });
  }

  return {
    firstDate,
    lastDate,
    hours: startTime ? `${startTime}〜${endTime}（日本時間）` : "終日",
    listMonth: new Date(firstWeekend).toISOString().slice(0, 7),
    input: {
      kind: "event",
      title,
      occurrences,
      location: venue ? { type: "external_venue", venue } : null,
      description: read("description") || null,
      participant_note: read("participant-note") || null,
      register_google_calendar: data.has("register_google_calendar"),
    },
  };
}

function focusHeading(heading: HTMLHeadingElement | null) {
  heading?.focus();
}

export function EventRegistration() {
  const [draft, setDraft] = useState<EventDraft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [registered, setRegistered] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);
  const submissionLock = useRef(false);
  const retryKeys = useRef(new Map<string, string>());
  const listLink = useAppLink(draft ? `/check?month=${draft.listMonth}` : "/check");

  function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = readEventDraft(event.currentTarget);
    if (typeof next === "string") {
      setError(next);
      return;
    }
    setError(null);
    setDraft(next);
  }

  async function register() {
    if (!draft || submissionLock.current || registered) return;
    const body = JSON.stringify(draft.input);
    const key = retryKeys.current.get(body) ?? crypto.randomUUID();
    retryKeys.current.set(body, key);
    submissionLock.current = true;
    setSubmitting(true);
    setError(null);

    try {
      await publishRegistration(draft.input, key);
      setRegistered(true);
    } catch (reason) {
      setError(reason instanceof RegistrationError ? reason.message : "登録に失敗しました。もう一度お試しください。");
    } finally {
      submissionLock.current = false;
      setSubmitting(false);
    }
  }

  function backToForm() {
    setError(null);
    setDraft(null);
    requestAnimationFrame(() => formRef.current?.querySelector("input")?.focus());
  }

  function registerAnotherEvent() {
    formRef.current?.reset();
    retryKeys.current.clear();
    setRegistered(false);
    backToForm();
  }

  return (
    <TCard as="section" className="register-card" aria-label="イベント登録">
      <div hidden={draft !== null}>
        <form ref={formRef} className="register-form" onSubmit={review} onChange={() => setError(null)}>
          <label className="register-field">
            <span>イベント名 <span className="register-badge" aria-hidden="true">必須</span></span>
            <input name="title" placeholder="例：冬の交流会" required />
          </label>
          <fieldset className="register-fieldset">
            <legend>開催日（土・日）</legend>
            <div className="register-field-grid">
              <label className="register-field">
                <span>開始日 <span className="register-badge" aria-hidden="true">必須</span></span>
                <input type="date" name="start-date" min={earliestDate} max={latestDate} required />
              </label>
              <label className="register-field">
                <span>終了日 <span className="register-badge" aria-hidden="true">任意</span></span>
                <input type="date" name="end-date" min={earliestDate} max={latestDate} />
              </label>
              <label className="register-field">
                <span>開始時刻 <span className="register-badge" aria-hidden="true">任意</span></span>
                <input type="time" name="start-time" />
              </label>
              <label className="register-field">
                <span>終了時刻 <span className="register-badge" aria-hidden="true">任意</span></span>
                <input type="time" name="end-time" />
              </label>
            </div>
            <p className="register-message">土日を含む日程を指定してください。終了日が空欄の場合は開始日のみ登録します。</p>
          </fieldset>
          <label className="register-field">
            <span>場所（会場） <span className="register-badge" aria-hidden="true">任意</span></span>
            <input name="venue" placeholder="例：学生会館" />
          </label>
          <label className="register-field">
            <span>イベント内容 <span className="register-badge" aria-hidden="true">任意</span></span>
            <textarea name="description" placeholder="例：参加者同士で作品を紹介する" />
          </label>
          <label className="register-field">
            <span>当日の案内 <span className="register-badge" aria-hidden="true">任意</span></span>
            <textarea name="participant-note" placeholder="集合場所や当日の流れなど" />
          </label>
          <p className="register-message">登録後、活動一覧の「土日のイベント」に掲載します。</p>
          {error && !draft && <p className="register-message" role="alert">{error}</p>}
          <RegistrationActions />
        </form>
      </div>

      {draft && !registered && (
        <div className="register-form">
          <h2 className="register-card-title" tabIndex={-1} ref={focusHeading}>登録内容を確認</h2>
          <div className="register-summary">
            <strong>{draft.input.title}</strong>
            <p>{makeDate(draft.firstDate)}{draft.firstDate !== draft.lastDate && `〜${makeDate(draft.lastDate)}`}</p>
            <p>{draft.hours}</p>
            <dl>
              {draft.input.location && <><dt>会場</dt><dd>{draft.input.location.venue}</dd></>}
              {draft.input.description && <><dt>イベント内容</dt><dd>{draft.input.description}</dd></>}
              {draft.input.participant_note && <><dt>当日の案内</dt><dd>{draft.input.participant_note}</dd></>}
              <dt>共有 Google カレンダー</dt>
              <dd>{draft.input.register_google_calendar ? "登録する" : "登録しない"}</dd>
            </dl>
          </div>
          {error && <p className="register-message" role="alert">{error}</p>}
          <div className="register-actions">
            <TButton tone="neutral-0" weight="bold" onClick={backToForm} disabled={submitting}>入力に戻る</TButton>
            <TButton tone="rose" weight="bold" className="register-primary" onClick={register} disabled={submitting}>
              {submitting ? "登録中…" : error ? "登録を再試行" : "イベントを登録"}
            </TButton>
          </div>
        </div>
      )}

      {draft && registered && (
        <div className="register-form">
          <h2 className="register-card-title" tabIndex={-1} ref={focusHeading}>イベントを登録しました</h2>
          <p className="register-message">「{draft.input.title}」を土日のイベントに掲載しました。</p>
          <div className="register-actions">
            <TButton tone="neutral-0" weight="bold" onClick={registerAnotherEvent}>別のイベントを登録</TButton>
            <TLinkButton {...listLink} tone="rose" weight="bold" className="register-primary">活動一覧で確認</TLinkButton>
          </div>
        </div>
      )}
    </TCard>
  );
}
