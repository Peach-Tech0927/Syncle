import { useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { TButton } from "tokiwagi-ui/react";
import type { ActivityDetail } from "../utils/activities";
import { eventDateLabels } from "../utils/date";
import { checkOrganizerAccess } from "../utils/organizer";
import { deleteActivity } from "./registration/api";
import "./logout.css";

// 運営メンバーにだけ表示する。権限を確認できない場合は表示しない。
export function DeleteActivityButton({ activity, listPath }: { activity: ActivityDetail; listPath: string }) {
  const navigate = useNavigate();
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const [allowed, setAllowed] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    checkOrganizerAccess(controller.signal)
      .then((access) => {
        if (!controller.signal.aborted) setAllowed(access === "allowed");
      })
      .catch(() => {});
    return () => controller.abort();
  }, [activity.id]);

  if (!allowed) return null;

  const dates = eventDateLabels(activity.occurrences.map((entry) => entry.date)).join("、").replace("、〜", "〜");
  const open = () => {
    setError(null);
    dialog.current?.showModal();
  };
  const confirm = async () => {
    setDeleting(true);
    setError(null);
    try {
      await deleteActivity(activity.id);
      dialog.current?.close();
      navigate(listPath, { replace: true });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "削除できませんでした。");
      setDeleting(false);
    }
  };

  return (
    <>
      <TButton type="button" size="sm" tone="neutral-0" weight="bold" className="compact-action detail-delete"
        aria-haspopup="dialog" onClick={open}>
        削除
      </TButton>
      <dialog ref={dialog} className="logout-dialog" aria-labelledby={titleId} aria-describedby={descriptionId}
        onCancel={(event) => { if (deleting) event.preventDefault(); }}>
        <h2 id={titleId}>{activity.kind === "event" ? "イベント" : "対面活動"}を削除しますか？</h2>
        <div id={descriptionId}>
          <dl className="delete-summary">
            <dt>タイトル</dt>
            <dd>{activity.title}</dd>
            <dt>開催日</dt>
            <dd>{dates}</dd>
          </dl>
          <p>活動一覧から削除し、送信前の Discord の当日案内を取り消します。元に戻すことはできません。</p>
        </div>
        {error && <p role="alert" className="delete-error">{error}</p>}
        <div className="logout-actions">
          <TButton type="button" size="sm" tone="neutral-0" disabled={deleting}
            onClick={() => dialog.current?.close()}>
            キャンセル
          </TButton>
          <TButton type="button" size="sm" tone="rose" disabled={deleting} onClick={() => void confirm()}>
            {deleting ? "削除しています" : "削除する"}
          </TButton>
        </div>
      </dialog>
    </>
  );
}
