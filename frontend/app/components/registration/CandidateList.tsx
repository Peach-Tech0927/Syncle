import { TButton, TCard, TCardTitle, TCheckbox } from "tokiwagi-ui/react";
import { candidateKey, candidateLabel, type RegistrationCandidate } from "./api";

export type CandidateListState =
  | { status: "loading" }
  | { status: "failed"; message: string }
  | { status: "loaded"; candidates: RegistrationCandidate[] };

interface CandidateListProps {
  list: CandidateListState;
  selectedKeys: ReadonlySet<string>;
  selectionLocked: boolean;
  onSelectionChange: (keys: Set<string>) => void;
  onRetry: () => void;
}

export function CandidateList({ list, selectedKeys, selectionLocked, onSelectionChange, onRetry }: CandidateListProps) {
  const candidates = list.status === "loaded" ? list.candidates : [];
  const availableKeys = candidates
    .filter((candidate) => candidate.registration_status === "unregistered")
    .map(candidateKey);
  const allSelected = availableKeys.length > 0 && availableKeys.every((key) => selectedKeys.has(key));
  const someSelected = availableKeys.some((key) => selectedKeys.has(key));

  function toggleCandidate(key: string, checked: boolean) {
    const next = new Set(selectedKeys);
    if (checked) next.add(key);
    else next.delete(key);
    onSelectionChange(next);
  }

  return (
    <TCard as="section" className="register-card" aria-labelledby="register-candidate-title">
      <div className="register-candidate-heading">
        <TCardTitle as="h2" id="register-candidate-title" className="register-card-title">確定した日程</TCardTitle>
        {list.status === "loaded" && <span className="register-badge">{candidates.length}件</span>}
      </div>
      {list.status === "loading" && <p className="register-candidate-state" role="status">確認中…</p>}
      {list.status === "failed" && (
        <div className="register-candidate-state">
          <p role="alert">{list.message}</p>
          <TButton type="button" tone="neutral-0" size="sm" onClick={onRetry}>読み込み直す</TButton>
        </div>
      )}
      {list.status === "loaded" && candidates.length === 0 && (
        <p className="register-candidate-state" role="status">この月に確定した日程はありません。</p>
      )}
      {candidates.length > 0 && (
        <>
          <p className="register-candidate-state">
            {availableKeys.length > 0 ? "登録する日程を選択してください。" : "すべての日程を登録済みです。"}
          </p>
          <table className="register-candidate-table" aria-labelledby="register-candidate-title">
            <thead>
              <tr>
                <th scope="col">
                  <TCheckbox
                    tone="rose"
                    aria-label="未登録の日程をすべて選択"
                    disabled={selectionLocked || availableKeys.length === 0}
                    checked={allSelected}
                    indeterminate={someSelected && !allSelected}
                    onChange={(event) => onSelectionChange(new Set(event.currentTarget.checked ? availableKeys : []))}
                  />
                </th>
                <th scope="col">開催日時</th>
                <th scope="col">状態</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((candidate) => {
                const key = candidateKey(candidate);
                const label = candidateLabel(candidate);
                const [date, hours] = label.split(" ");
                const registered = candidate.registration_status === "registered";
                return (
                  <tr key={key}>
                    <td>
                      <TCheckbox
                        tone="rose"
                        aria-label={`${label}を選択`}
                        checked={!registered && selectedKeys.has(key)}
                        disabled={registered || selectionLocked}
                        onChange={(event) => toggleCandidate(key, event.currentTarget.checked)}
                      />
                    </td>
                    <th scope="row">
                      <time dateTime={candidate.starts_at}>
                        {date}{" "}<span className="register-candidate-time">{hours}</span>
                      </time>
                    </th>
                    <td>
                      <span className="register-candidate-status" data-status={candidate.registration_status}>
                        {registered ? "登録済み" : "未登録"}
                      </span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </TCard>
  );
}
