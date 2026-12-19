import { useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router";
import { TButton, TCard, TCardTitle, TLinkButton } from "tokiwagi-ui/react";
import "tokiwagi-ui/button.css";
import "tokiwagi-ui/link-button.css";
import { SchedulingApiError, schedulingRequest } from "./scheduling";
import "./scheduling.css";

type AccessState = "checking" | "allowed" | "sign-in" | "forbidden" | "error";

type OrganizerIdentity = {
  permissions?: { access_scheduling?: boolean };
};

export default function OrganizerGate({ children }: { children: ReactNode }) {
  const { pathname, search } = useLocation();
  const [access, setAccess] = useState<AccessState>("checking");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();

    schedulingRequest<OrganizerIdentity | null>("/api/me", { signal: controller.signal })
      .then((identity) => {
        if (controller.signal.aborted) return;
        const permitted = identity?.permissions?.access_scheduling;
        if (typeof permitted !== "boolean") {
          setAccess("error");
          return;
        }
        setAccess(permitted ? "allowed" : "forbidden");
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof SchedulingApiError && error.status === 401) setAccess("sign-in");
        else if (error instanceof SchedulingApiError && error.status === 403) setAccess("forbidden");
        else setAccess("error");
      });

    return () => controller.abort();
  }, [attempt]);

  function retry() {
    setAccess("checking");
    setAttempt((value) => value + 1);
  }

  if (access === "allowed") return children;

  return (
    <main className="page-shell scheduling-page" aria-labelledby="organizer-gate-title">
      <div className="scheduling-heading">
        <h1 id="organizer-gate-title">運営ログイン</h1>
        <span className="scheduling-organization">
          <img src="/scheduling-icons/lock.svg" alt="" width={16} height={16} />
          運営向け
        </span>
      </div>
      <TCard as="section" className="scheduling-card scheduling-gate-card scheduling-stack">
        {access === "checking" && <p role="status">運営権限を確認しています。</p>}
        {access === "sign-in" && (
          <>
            <TCardTitle as="h2">ログインが必要です</TCardTitle>
            <p className="scheduling-muted">運営メンバーとして登録したメールアドレスでログインしてください。</p>
            <div className="scheduling-actions">
              {/* Cloudflare Access を経由するため、ブラウザーで保護されたページを開き直す。 */}
              <TLinkButton href={`${pathname}${search}`} tone="rose" weight="bold">
                ログインする
              </TLinkButton>
            </div>
          </>
        )}
        {access === "forbidden" && (
          <>
            <TCardTitle as="h2">運営権限がありません</TCardTitle>
            <p className="scheduling-muted">日程調整権限のあるメールアドレスでログインしてください。</p>
            <div className="scheduling-actions">
              <TLinkButton href="/cdn-cgi/access/logout" tone="neutral-0" weight="bold">
                ログアウトする
              </TLinkButton>
            </div>
          </>
        )}
        {access === "error" && (
          <>
            <p className="scheduling-error" role="alert">運営権限を確認できませんでした。</p>
            <div className="scheduling-actions">
              <TButton type="button" tone="neutral-0" onClick={retry}>再読み込み</TButton>
            </div>
          </>
        )}
      </TCard>
    </main>
  );
}
