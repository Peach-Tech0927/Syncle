import { useId } from "react";
import { TCard, TCardTitle, TLinkButton } from "tokiwagi-ui/react";
import { useAppLink } from "../../utils/navigation";
import { formatCandidateTime, type Cycle } from "./scheduling";
import "./SchedulingResult.css";

export default function SchedulingResult({ cycle }: { cycle: Cycle }) {
  const titleId = useId();
  const registrationLink = useAppLink(`/register?tab=activity&month=${cycle.target_month}`);
  const result = cycle.result;
  const eligibleIds = new Set(result && "eligible_candidate_ids" in result ? result.eligible_candidate_ids : []);
  const confirmed = cycle.status === "aggregated";
  const processing = cycle.status === "processing";
  const candidates = confirmed
    ? cycle.candidates.filter(({ id }) => eligibleIds.has(id))
      .sort((a, b) => Date.parse(a.starts_at) - Date.parse(b.starts_at))
    : [];
  const hasConfirmedDates = candidates.length > 0;
  const label = hasConfirmedDates ? "日程確定" : processing ? "集計中" : "日程未確定";

  return (
    <TCard as="section" className="scheduling-card scheduling-result" aria-labelledby={titleId}>
      <TCardTitle as="h2" id={titleId}>自動調整の結果</TCardTitle>
      <div className="scheduling-result-details" aria-live="polite">
        <p className="scheduling-result-state" data-confirmed={hasConfirmedDates}>
          <img
            src={hasConfirmedDates ? "/scheduling-icons/check.svg" : "/scheduling-icons/information.svg"}
            alt=""
            width={16}
            height={16}
          />
          {label}
        </p>
        {hasConfirmedDates ? (
          <>
            <ul className="scheduling-result-dates" aria-label="確定した候補日時">
              {candidates.map((candidate) => <li key={candidate.id}>{formatCandidateTime(candidate)}</li>)}
            </ul>
            <TLinkButton {...registrationLink} className="scheduling-result-register" size="sm" tone="rose" weight="bold">
              教室を登録
            </TLinkButton>
          </>
        ) : (
          <p className="scheduling-muted">
            {processing ? "回答を集計しています。"
              : confirmed ? "確定した候補日時を取得できませんでした。"
              : "全員が参加できる候補日がありませんでした。"}
          </p>
        )}
      </div>
    </TCard>
  );
}
