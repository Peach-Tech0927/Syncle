import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import { useSearchParams } from "react-router";
import { TButton, TIcon } from "tokiwagi-ui/react";
import { ActivityRegistration } from "../components/registration/ActivityRegistration";
import { CandidateList, type CandidateListState } from "../components/registration/CandidateList";
import { EventRegistration } from "../components/registration/EventRegistration";
import { OrganizerRegistrationGate } from "../components/registration/OrganizerRegistrationGate";
import {
  candidateKey, listRegistrationCandidates, registrationDate, RegistrationError,
  type RegistrationCandidate,
} from "../components/registration/api";
import { calendarDate, localDateKey } from "../utils/date";
import "./registration.css";

const registrationTabs = [
  { id: "activity", label: "対面活動", icon: "calendar-check" },
  { id: "event", label: "イベント", icon: "calendar" },
] as const;

type RegistrationTab = (typeof registrationTabs)[number]["id"];

function getMonth(value: string | null) {
  if (value && /^(?!0000)\d{4}-(0[1-9]|1[0-2])$/.test(value)) return value;
  return registrationDate(new Date().toISOString()).slice(0, 7);
}

function getLoadError(error: unknown) {
  if (error instanceof RegistrationError) {
    if (error.status === 401) return "ログインの有効期限が切れました。再度ログインしてください。";
    if (error.status === 403) return "日程の登録に必要な運営権限がありません。";
  }
  return "確定した日程の読み込みに失敗しました。";
}

function ActivityRegistrationPanel({ month, selectionLocked, onSelectionLockChange }: {
  month: string;
  selectionLocked: boolean;
  onSelectionLockChange: (locked: boolean) => void;
}) {
  const [list, setList] = useState<CandidateListState>({ status: "loading" });
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    const controller = new AbortController();
    listRegistrationCandidates(month, controller.signal).then(
      (candidates) => {
        if (!controller.signal.aborted) setList({ status: "loaded", candidates });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setList({ status: "failed", message: getLoadError(error) });
      },
    );
    return () => controller.abort();
  }, [month, loadAttempt]);

  function retryLoading() {
    setList({ status: "loading" });
    setLoadAttempt((attempt) => attempt + 1);
  }

  function markRegistered(candidate: RegistrationCandidate, activityId: string) {
    const key = candidateKey(candidate);
    setList((current) => {
      if (current.status !== "loaded") return current;
      return {
        status: "loaded",
        candidates: current.candidates.map((item) => candidateKey(item) === key
          ? { ...item, registration_status: "registered", activity_id: activityId }
          : item),
      };
    });
    setSelectedKeys((current) => {
      const next = new Set(current);
      next.delete(key);
      return next;
    });
  }

  return (
    <div className="register-candidate-layout">
      <CandidateList
        list={list}
        selectedKeys={selectedKeys}
        selectionLocked={selectionLocked}
        onSelectionChange={setSelectedKeys}
        onRetry={retryLoading}
      />
      {list.status === "loaded" && (
        <ActivityRegistration
          candidates={list.candidates.filter((candidate) => selectedKeys.has(candidateKey(candidate)))}
          onRegistered={markRegistered}
          onSelectionLockChange={onSelectionLockChange}
        />
      )}
    </div>
  );
}

function ActivityRegistrationSection({ month, onMonthChange }: {
  month: string;
  onMonthChange: (month: string) => void;
}) {
  const [lockedMonth, setLockedMonth] = useState<string | null>(null);
  const selectionLocked = month === lockedMonth;
  const [year, monthNumber] = month.split("-").map(Number);

  function moveMonth(offset: number) {
    onMonthChange(localDateKey(calendarDate(year, monthNumber + offset, 1)).slice(0, 7));
  }

  const handleSelectionLock = useCallback((locked: boolean) => {
    setLockedMonth((previous) => {
      if (locked) return month;
      return previous === month ? null : previous;
    });
  }, [month]);

  useEffect(() => () => handleSelectionLock(false), [handleSelectionLock]);

  return (
    <>
      <div className="register-month" role="group" aria-label="対面活動の対象月">
        <TButton type="button" size="sm" tone="neutral-0" aria-label="前の月"
          disabled={selectionLocked || month === "0001-01"} onClick={() => moveMonth(-1)}>
          <TIcon name="chevron-left" size={20} aria-hidden="true" />
        </TButton>
        <span aria-live="polite">{year}年{monthNumber}月</span>
        <TButton type="button" size="sm" tone="neutral-0" aria-label="次の月"
          disabled={selectionLocked || month === "9999-12"} onClick={() => moveMonth(1)}>
          <TIcon name="chevron-right" size={20} aria-hidden="true" />
        </TButton>
      </div>
      <ActivityRegistrationPanel key={month} month={month}
        selectionLocked={selectionLocked} onSelectionLockChange={handleSelectionLock} />
    </>
  );
}

function RegistrationPanels() {
  const [searchParams, setSearchParams] = useSearchParams();
  const tabButtons = useRef<Partial<Record<RegistrationTab, HTMLButtonElement>>>({});
  const tab: RegistrationTab = searchParams.get("tab") === "event" ? "event" : "activity";
  const month = getMonth(searchParams.get("month"));

  function selectTab(nextTab: RegistrationTab) {
    if (tab === nextTab) return;
    const next = new URLSearchParams(searchParams);
    if (nextTab === "activity") next.delete("tab");
    else next.set("tab", nextTab);
    setSearchParams(next, { preventScrollReset: true });
  }

  function changeMonth(nextMonth: string) {
    const next = new URLSearchParams(searchParams);
    next.set("month", nextMonth);
    setSearchParams(next, { preventScrollReset: true });
  }

  function handleTabKey(event: KeyboardEvent<HTMLButtonElement>) {
    let nextTab: RegistrationTab;
    switch (event.key) {
      case "ArrowLeft":
      case "ArrowRight":
        nextTab = tab === "activity" ? "event" : "activity";
        break;
      case "Home":
        nextTab = "activity";
        break;
      case "End":
        nextTab = "event";
        break;
      default:
        return;
    }
    event.preventDefault();
    selectTab(nextTab);
    tabButtons.current[nextTab]?.focus();
  }

  return (
    <>
      <div className="register-tabs" role="tablist" aria-label="登録する予定">
        {registrationTabs.map(({ id, label, icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            id={`register-tab-${id}`}
            aria-selected={tab === id}
            aria-controls={`register-panel-${id}`}
            tabIndex={tab === id ? 0 : -1}
            ref={(element) => { tabButtons.current[id] = element ?? undefined; }}
            onClick={() => selectTab(id)}
            onKeyDown={handleTabKey}
          >
            <TIcon name={icon} size={id === "activity" ? 24 : 20} aria-hidden="true" />
            {label}
          </button>
        ))}
      </div>
      <div className="register-panel" role="tabpanel" id="register-panel-activity"
        aria-labelledby="register-tab-activity" hidden={tab !== "activity"}>
        <ActivityRegistrationSection month={month} onMonthChange={changeMonth} />
      </div>
      <div className="register-panel" role="tabpanel" id="register-panel-event"
        aria-labelledby="register-tab-event" hidden={tab !== "event"}>
        <EventRegistration />
      </div>
    </>
  );
}

export default function Register() {
  return (
    <main className="page-shell register-page" aria-labelledby="register-title">
      <div className="register-heading">
        <h1 id="register-title">日程を登録する</h1>
        <span className="register-badge"><TIcon name="lock" size={16} aria-hidden="true" />運営向け</span>
      </div>
      <OrganizerRegistrationGate>
        <RegistrationPanels />
      </OrganizerRegistrationGate>
    </main>
  );
}
