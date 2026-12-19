import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { TButton, TCard, TCardTitle, TSelect } from "tokiwagi-ui/react";
import "tokiwagi-ui/select.css";
import CandidateEditor from "./CandidateEditor";
import ResponseForm from "./ResponseForm";
import SchedulingResult from "./SchedulingResult";
import StartConfirmation from "./StartConfirmation";
import {
  currentMonth,
  formatDateTime,
  isSchedulingMonth,
  monthLabel,
  schedulingRequest,
  SchedulingApiError,
  shiftMonth,
  type Cycle,
  type CycleEnvelope,
  type CycleList,
  type CycleSetup,
  type DraftCandidate,
  type SavedResponse,
} from "./scheduling";
import "./scheduling.css";

type View =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "setup"; setup: CycleSetup }
  | { kind: "cycle"; cycle: Cycle };

type Schedule = {
  requestKey: string;
  view: View;
};

const loading: View = { kind: "loading" };

async function loadSchedule(
  month: string,
  cycleId: string | null,
  signal: AbortSignal,
): Promise<View> {
  if (!cycleId) {
    const { cycles } = await schedulingRequest<CycleList>(
      `/api/scheduling?month=${encodeURIComponent(month)}`,
      { signal },
    );
    cycleId = cycles[0]?.id ?? null;
  }
  if (!cycleId) {
    const setup = await schedulingRequest<CycleSetup>(
      `/api/scheduling/setup?kind=activity&target_month=${encodeURIComponent(month)}`,
      { signal },
    );
    // 一覧の取得後に受付が始まっていた場合も、その調整回を開く。
    if (!setup.existing_cycle_id) return { kind: "setup", setup };
    cycleId = setup.existing_cycle_id;
  }
  const { cycle } = await schedulingRequest<CycleEnvelope>(
    `/api/scheduling/${encodeURIComponent(cycleId)}`,
    { signal },
  );
  return { kind: "cycle", cycle };
}

function errorMessage(error: unknown) {
  if (error instanceof SchedulingApiError) {
    if (error.status === 401)
      return "ログインの有効期限が切れました。ページを開き直してください。";
    if (error.status === 403) return "日程調整の権限がありません。";
    if (error.status === 404) return "指定された調整回が見つかりません。";
  }
  return "日程調整の情報を読み込めませんでした。";
}

function monthOptions(month: string) {
  return Array.from({ length: 13 }, (_, index) => shiftMonth(month, index - 6))
    .filter(isSchedulingMonth)
    .map((value) => ({ value, label: monthLabel(value) }));
}

function useDeadlineClosed(deadline: string | undefined) {
  const [, refreshClock] = useState(0);
  // API は回答締切の秒が終わるまで受け付ける。
  const cutoff = deadline ? Date.parse(deadline) + 1000 : undefined;

  useEffect(() => {
    if (cutoff === undefined || cutoff <= Date.now()) return;
    let timer: number;
    const update = () => {
      const remaining = cutoff - Date.now();
      if (remaining <= 0) {
        refreshClock((value) => value + 1);
      } else {
        timer = window.setTimeout(update, Math.min(remaining, 2_147_483_647));
      }
    };
    update();
    return () => window.clearTimeout(timer);
  }, [cutoff]);

  return cutoff !== undefined && cutoff <= Date.now();
}

function Deadlines({ schedule }: { schedule: Cycle | CycleSetup }) {
  return (
    <TCard
      as="section"
      className="scheduling-card scheduling-deadlines"
      aria-labelledby="scheduling-deadlines-title"
    >
      <div className="scheduling-deadlines-heading">
        <TCardTitle as="h2" id="scheduling-deadlines-title">
          受付スケジュール
        </TCardTitle>
        <span>日本時間</span>
      </div>
      <dl className="scheduling-meta">
        <div>
          <dt>
            <span className="scheduling-deadline-icon">
              <img
                src="/scheduling-icons/calendar-clock.svg"
                alt=""
                width={24}
                height={24}
              />
            </span>
            回答締切
          </dt>
          <dd>
            <time dateTime={schedule.answer_deadline_at}>
              {formatDateTime(schedule.answer_deadline_at)}
            </time>
          </dd>
        </div>
      </dl>
    </TCard>
  );
}

function SetupEditor({
  setup,
  closed,
  onStarted,
  onConflict,
}: {
  setup: CycleSetup;
  closed: boolean;
  onStarted: (cycle: Cycle) => void;
  onConflict: () => void;
}) {
  const [candidates, setCandidates] = useState<DraftCandidate[]>([]);
  const [reviewing, setReviewing] = useState(false);

  if (closed)
    return (
      <p role="status">この月の回答締切を過ぎたため、受付を開始できません。</p>
    );

  if (reviewing) {
    return (
      <StartConfirmation
        setup={setup}
        candidates={candidates}
        onBack={() => setReviewing(false)}
        onStarted={onStarted}
        onConflict={onConflict}
      />
    );
  }

  return (
    <CandidateEditor
      month={setup.target_month}
      value={candidates}
      onChange={setCandidates}
      onReview={() => setReviewing(true)}
    />
  );
}

export default function SchedulingPage() {
  const [params, setParams] = useSearchParams();
  const [defaultMonth] = useState(() => shiftMonth(currentMonth(), 1));
  const monthParam = params.get("month");
  const month = isSchedulingMonth(monthParam) ? monthParam : defaultMonth;
  const cycleId = params.get("cycle");
  const requestKey = cycleId ? `cycle:${cycleId}` : `month:${month}`;
  const [retry, setRetry] = useState(0);
  const [schedule, setSchedule] = useState<Schedule>({
    requestKey,
    view: loading,
  });
  const view = schedule.requestKey === requestKey ? schedule.view : loading;
  const activeSchedule =
    view.kind === "cycle"
      ? view.cycle
      : view.kind === "setup"
        ? view.setup
        : null;
  const activeMonth = activeSchedule?.target_month ?? month;
  const closed = useDeadlineClosed(activeSchedule?.answer_deadline_at);

  useEffect(() => {
    const controller = new AbortController();
    setSchedule({ requestKey, view: loading });
    loadSchedule(month, cycleId, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted)
          setSchedule({ requestKey, view: result });
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setSchedule({
            requestKey,
            view: { kind: "error", message: errorMessage(error) },
          });
        }
      });
    return () => controller.abort();
  }, [month, cycleId, requestKey, retry]);

  function moveToMonth(nextMonth: string) {
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      next.delete("cycle");
      next.set("month", nextMonth);
      return next;
    });
  }

  function reload() {
    setRetry((value) => value + 1);
  }

  function showStartedCycle(cycle: Cycle) {
    setSchedule((previous) => {
      if (previous.requestKey !== requestKey || previous.view.kind !== "setup")
        return previous;
      return { requestKey, view: { kind: "cycle", cycle } };
    });
  }

  function showSavedResponse(response: SavedResponse) {
    setSchedule((previous) => {
      if (previous.requestKey !== requestKey || previous.view.kind !== "cycle")
        return previous;
      return {
        requestKey,
        view: { kind: "cycle", cycle: { ...previous.view.cycle, ...response } },
      };
    });
  }

  return (
    <main
      className="page-shell scheduling-page"
      aria-labelledby="scheduling-title"
    >
      <div className="scheduling-heading">
        <h1 id="scheduling-title">日程調整</h1>
        <span className="scheduling-organization">
          <img src="/scheduling-icons/lock.svg" alt="" width={16} height={16} />
          運営向け
        </span>
      </div>
      <div className="scheduling-layout">
        <div className="scheduling-stack">
          <TCard as="section" className="scheduling-card scheduling-stack">
            {view.kind === "setup" && (
              <TCardTitle as="h2">回答受付の準備</TCardTitle>
            )}
            <TSelect
              className="scheduling-month"
              label="対象月"
              options={monthOptions(activeMonth)}
              size="lg"
              value={activeMonth}
              onChange={(event) => moveToMonth(event.currentTarget.value)}
            />
            {view.kind === "loading" && (
              <p role="status">日程調整の情報を読み込み中です。</p>
            )}
            {view.kind === "error" && (
              <div className="scheduling-stack">
                <p className="scheduling-error" role="alert">
                  {view.message}
                </p>
                <div className="scheduling-actions">
                  <TButton type="button" tone="neutral-0" onClick={reload}>
                    再読み込み
                  </TButton>
                  {cycleId && (
                    <TButton
                      type="button"
                      tone="neutral-0"
                      onClick={() => moveToMonth(month)}
                    >
                      対象月に戻る
                    </TButton>
                  )}
                </div>
              </div>
            )}
            {view.kind === "setup" && (
              <SetupEditor
                key={view.setup.target_month}
                setup={view.setup}
                closed={closed}
                onStarted={showStartedCycle}
                onConflict={reload}
              />
            )}
          </TCard>
          {view.kind === "cycle" &&
            (view.cycle.status === "collecting" ? (
              closed ? (
                <TCard
                  as="section"
                  className="scheduling-card scheduling-stack"
                >
                  <TCardTitle as="h2">回答受付終了</TCardTitle>
                  <p className="scheduling-muted">
                    集計結果が反映されるまでお待ちください。
                  </p>
                  <TButton type="button" tone="neutral-0" onClick={reload}>
                    調整状況を読み込む
                  </TButton>
                </TCard>
              ) : (
                <ResponseForm
                  key={view.cycle.id}
                  cycle={view.cycle}
                  onSaved={showSavedResponse}
                  onClosed={reload}
                />
              )
            ) : (
              <SchedulingResult cycle={view.cycle} />
            ))}
        </div>
        {activeSchedule && <Deadlines schedule={activeSchedule} />}
      </div>
    </main>
  );
}
