import { TCard } from "tokiwagi-ui/react";
import { makeWeekdayWeeks } from "../utils/date";
import type { Candidate } from "../types/type";
import { formatTime, answerLabel } from "../utils/month";

export function CandidateCalendar({
  year,
  month,
  candidates,
  answers,
}: {
  year: number;
  month: number;
  candidates: Candidate[];
  answers: Record<string, string>;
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
                    {date && Number(date.slice(-2))}
                    {candidate && (
                      <>
                        <div>
                          {formatTime(candidate.starts_at)}〜
                          {formatTime(candidate.ends_at)}
                        </div>
                        <div>{answerLabel(answers[candidate.id])}</div>
                      </>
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
