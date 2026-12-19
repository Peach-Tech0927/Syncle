import { useId } from "react";
import { TButton } from "tokiwagi-ui/react";
import "tokiwagi-ui/button.css";
import { monthLabel, type DraftCandidate } from "./scheduling";
import "./CandidateEditor.css";

const weekdays = ["月", "火", "水", "木", "金"];
const dateLabel = new Intl.DateTimeFormat("ja-JP", {
  timeZone: "Asia/Tokyo",
  month: "long",
  day: "numeric",
  weekday: "short",
});
const timePattern = /^(?:[01]\d|2[0-3]):[0-5]\d$/;

type Props = {
  month: string;
  value: DraftCandidate[];
  onChange: (next: DraftCandidate[]) => void;
  onReview: () => void;
  disabled?: boolean;
};

function monthWeeks(month: string) {
  const first = new Date(`${month}-01T00:00:00Z`);
  const last = new Date(first);
  last.setUTCMonth(last.getUTCMonth() + 1, 0);
  const offset = (first.getUTCDay() + 6) % 7;
  const length = last.getUTCDate();

  return Array.from({ length: Math.ceil((offset + length) / 7) }, (_, week) =>
    weekdays.map((_, column) => {
      const day = week * 7 + column - offset + 1;
      return day >= 1 && day <= length ? day : null;
    }),
  ).filter((days) => days.some((day) => day !== null));
}

function candidateDateLabel(date: string) {
  return dateLabel.format(new Date(`${date}T00:00:00Z`));
}

function timeError({ start, end }: DraftCandidate) {
  if (!timePattern.test(start) || !timePattern.test(end)) {
    return "開始と終了の時刻を入力してください。";
  }
  if (end <= start) {
    return "終了時刻は開始時刻より後にしてください。";
  }
  return null;
}

export default function CandidateEditor({ month, value, onChange, onReview, disabled }: Props) {
  const id = useId();
  const candidates = [...value].sort((first, second) => first.date.localeCompare(second.date));
  const dates = new Set(candidates.map((candidate) => candidate.date));
  const valid = candidates.length > 0 && candidates.every((candidate) => !timeError(candidate));

  function toggleDate(date: string) {
    if (dates.has(date)) {
      onChange(value.filter((candidate) => candidate.date !== date));
    } else {
      onChange([...value, { date, start: "17:00", end: "20:00" }]);
    }
  }

  function changeTime(date: string, field: "start" | "end", time: string) {
    onChange(value.map((candidate) => (
      candidate.date === date ? { ...candidate, [field]: time } : candidate
    )));
  }

  return (
    <div className="candidate-editor">
      <section className="candidate-editor-section" aria-labelledby={`${id}-calendar`}>
        <h3 id={`${id}-calendar`}>候補日を選択</h3>
        <p className="scheduling-muted">日付を押して追加・解除できます。</p>
        <div className="candidate-calendar">
          <table aria-label={`${monthLabel(month)}の候補日カレンダー`}>
            <thead>
              <tr>
                {weekdays.map((weekday) => <th scope="col" key={weekday}>{weekday}</th>)}
              </tr>
            </thead>
            <tbody>
              {monthWeeks(month).map((week, index) => (
                <tr key={index}>
                  {week.map((day, column) => {
                    if (day === null) return <td key={weekdays[column]} />;
                    const date = `${month}-${String(day).padStart(2, "0")}`;
                    const selected = dates.has(date);
                    return (
                      <td key={weekdays[column]}>
                        <button
                          className="candidate-calendar-day"
                          type="button"
                          disabled={disabled}
                          aria-label={candidateDateLabel(date)}
                          aria-pressed={selected}
                          onClick={() => toggleDate(date)}
                        >
                          <span>{day}</span>
                          {selected && <img src="/scheduling-icons/selected-day.svg" alt="" />}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="candidate-editor-section" aria-labelledby={`${id}-selection`}>
        <div className="candidate-editor-heading">
          <h3 id={`${id}-selection`}>選択した候補日</h3>
          <span className="candidate-editor-count" role="status">{candidates.length}日</span>
        </div>
        {candidates.length > 0 && (
          <>
            <p className="scheduling-muted">日ごとに開始・終了時刻を入力します。</p>
            <ul className="candidate-editor-times">
              {candidates.map((candidate) => {
                const rowId = `${id}-${candidate.date}`;
                const error = timeError(candidate);
                const bothTimesEntered = candidate.start !== "" && candidate.end !== "";
                return (
                  <li className="candidate-editor-row" key={candidate.date}>
                    <div role="group" aria-labelledby={rowId}>
                      <h4 id={rowId}>{candidateDateLabel(candidate.date)}</h4>
                      <div className="candidate-editor-fields">
                        <label>
                          開始
                          <input
                            type="time"
                            value={candidate.start}
                            onChange={(event) => changeTime(candidate.date, "start", event.target.value)}
                            disabled={disabled}
                            required
                          />
                        </label>
                        <label>
                          終了
                          <input
                            type="time"
                            value={candidate.end}
                            onChange={(event) => changeTime(candidate.date, "end", event.target.value)}
                            disabled={disabled}
                            aria-invalid={bothTimesEntered && error ? true : undefined}
                            aria-describedby={bothTimesEntered && error ? `${rowId}-error` : undefined}
                            required
                          />
                        </label>
                      </div>
                      {bothTimesEntered && error && (
                        <p className="candidate-editor-error" id={`${rowId}-error`} role="alert">
                          {error}
                        </p>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </section>

      <div className="candidate-editor-footer">
        <p className="candidate-editor-note scheduling-muted">
          <img src="/scheduling-icons/lock.svg" alt="" />
          受付を開始すると、対象月・候補日・時刻が固定されます。
        </p>
        <TButton
          className="candidate-editor-review"
          size="md"
          tone="rose"
          weight="bold"
          onClick={onReview}
          disabled={disabled || !valid}
        >
          確認へ進む
        </TButton>
      </div>
    </div>
  );
}
