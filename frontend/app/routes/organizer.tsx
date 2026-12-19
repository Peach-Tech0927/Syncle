import { useEffect, useState } from "react";
import { Navigate, Outlet, useLocation } from "react-router";
import { Header } from "../components/Header";
import { checkOrganizerAccess, sessionExpired, type OrganizerAccess } from "../utils/organizer";

function OrganizerGate() {
  const { pathname, search, hash } = useLocation();
  const [access, setAccess] = useState<OrganizerAccess | "checking">("checking");

  useEffect(() => {
    const controller = new AbortController();
    const expire = () => setAccess("login");
    const restore = (event: PageTransitionEvent) => {
      if (event.persisted) window.location.reload();
    };
    window.addEventListener(sessionExpired, expire);
    window.addEventListener("pageshow", restore);
    checkOrganizerAccess(controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) setAccess(next);
      })
      .catch(() => {
        if (!controller.signal.aborted) setAccess("error");
      });
    return () => {
      controller.abort();
      window.removeEventListener(sessionExpired, expire);
      window.removeEventListener("pageshow", restore);
    };
  }, []);

  if (access === "checking" || access === "allowed") {
    return (
      <>
        <Header organizer={access === "allowed"} showLogout={access === "allowed"} />
        {access === "allowed"
          ? <Outlet />
          : <main className="page-shell"><p role="status">運営権限を確認しています。</p></main>}
      </>
    );
  }

  const params = new URLSearchParams({ returnTo: pathname + search + hash });
  return <Navigate to={`/login?${params}`} replace state={{ access }} />;
}

export default function Organizer() {
  // 登録と調整を行き来するときは前の画面の権限判定を引き継がない。
  const { pathname } = useLocation();
  return <OrganizerGate key={pathname} />;
}
