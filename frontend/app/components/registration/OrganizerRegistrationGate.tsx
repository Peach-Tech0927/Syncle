import { useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router";
import { TButton, TLinkButton } from "tokiwagi-ui/react";

type AccessState = "loading" | "allowed" | "login" | "forbidden" | "error";

async function checkAccess(signal: AbortSignal): Promise<AccessState> {
  const response = await fetch("/api/me", { signal, cache: "no-store" });
  if (response.status === 401) return "login";
  if (response.status === 403) return "forbidden";
  if (!response.ok) return "error";
  const { permissions } = await response.json();
  return permissions.access_scheduling === true ? "allowed" : "forbidden";
}

export function OrganizerRegistrationGate({ children }: { children: ReactNode }) {
  const { pathname, search } = useLocation();
  const [state, setState] = useState<AccessState>("loading");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    checkAccess(controller.signal)
      .then((nextState) => {
        if (!controller.signal.aborted) setState(nextState);
      })
      .catch(() => {
        if (!controller.signal.aborted) setState("error");
      });
    return () => controller.abort();
  }, [attempt]);

  if (state === "allowed") return children;

  return (
    <section className="register-card" aria-label="運営ログイン">
      {state === "loading" && <p role="status">運営権限を確認しています。</p>}
      {state === "login" && (
        <>
          <h2 className="register-card-title">運営ログイン</h2>
          <p>運営メンバーとして登録したメールアドレスでログインしてください。</p>
          <div className="register-actions">
            <TLinkButton href={pathname + search} tone="rose" className="register-primary">ログインする</TLinkButton>
          </div>
        </>
      )}
      {state === "forbidden" && (
        <>
          <h2 className="register-card-title">運営権限がありません</h2>
          <p>運営権限のあるアカウントでログインしてください。</p>
          <div className="register-actions">
            <TLinkButton href="/cdn-cgi/access/logout" tone="neutral-0">ログアウトする</TLinkButton>
          </div>
        </>
      )}
      {state === "error" && (
        <>
          <p role="alert">運営権限の確認に失敗しました。</p>
          <div className="register-actions">
            <TButton type="button" tone="neutral-0" onClick={() => {
              setState("loading");
              setAttempt((current) => current + 1);
            }}>再試行</TButton>
          </div>
        </>
      )}
    </section>
  );
}
