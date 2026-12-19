import { useEffect, useState } from "react";
import { Outlet, useMatch } from "react-router";
import { Header } from "../components/Header";
import { checkOrganizerAccess, sessionExpired } from "../utils/organizer";

export default function PublicLayout() {
  // 確認できるまでは運営向けメニューもログイン・ログアウトも出さない。
  // 運営権限がなくても Access にログイン済み（403）ならログアウトを出す。
  // ログイン画面ではメニュー自体を出さないので確認しない。
  const login = useMatch("/login") !== null;
  const [access, setAccess] = useState<"checking" | "organizer" | "member" | "guest">("checking");

  useEffect(() => {
    if (login) return;
    const controller = new AbortController();
    const expire = () => setAccess("guest");
    window.addEventListener(sessionExpired, expire);
    checkOrganizerAccess(controller.signal)
      .then((access) => {
        if (!controller.signal.aborted) setAccess(access === "allowed" ? "organizer" : access === "forbidden" ? "member" : "guest");
      })
      .catch(() => {
        if (!controller.signal.aborted) setAccess("guest");
      });
    return () => {
      controller.abort();
      window.removeEventListener(sessionExpired, expire);
    };
  }, [login]);

  return (
    <>
      <Header
        organizer={access === "organizer"}
        showLogout={access === "organizer" || access === "member"}
        showLogin={access === "guest"}
      />
      <Outlet />
    </>
  );
}
