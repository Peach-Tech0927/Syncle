import { TCard } from "tokiwagi-ui/react";
import { makeWeekdayWeeks } from "../utils/date";
import type { Candidate } from "../types/type";
import { formatTime, answerLabel } from "../utils/month";

export function CandidateCalendar({
  year,
  month,
  candidates,
  answers,
  onSelect,
}: {
  year: number;
  month: number;
  candidates: Candidate[];
  answers: Record<string, string>;
  onSelect: (id: string) => void;
}) {
  const weekdays = ["月", "火", "水", "木", "金"];
  const weeks = makeWeekdayWeeks(year, month);

  return (
    <TCard as="section" className="surface-card weekday-panel">
      <table className="weekday-table">
        <thead>
          <tr>
            {weekdays.map((day) => (
              <th key={day} scope="col">
                {day}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {weeks.map((week) => (
            <tr key={week.find((date) => date !== null)}>
              {week.map((date, column) => {
                const candidate = candidates.find(
                  (c) => c.starts_at.slice(0, 10) === date,
                );
                return (
                  <td key={weekdays[column]}>
                    {candidate ? (
                      <button
                        type="button"
                        onClick={() => onSelect(candidate.id)}
                        style={{
                          width: "100%",
                          border: "1px solid #71717A",
                          borderRadius: "8px",
                          backgroundColor: "white",
                          padding: "6px 4px",
                        }}
                      >
                        {Number(candidate.starts_at.slice(8, 10))}
                        <div>
                          {formatTime(candidate.starts_at)}〜
                          {formatTime(candidate.ends_at)}
                        </div>
                        <div>{answerLabel(answers[candidate.id])}</div>
                      </button>
                    ) : (
                      date && Number(date.slice(-2))
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </TCard>
  );
}
