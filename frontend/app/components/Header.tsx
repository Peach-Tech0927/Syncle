import { useMatch } from "react-router";
import { THeader, THeaderLink, THeaderSection, TIcon } from "tokiwagi-ui/react";
import { useAppLink } from "../utils/navigation";
import { LogoutButton } from "./LogoutButton";

// 日程登録と日程調整は運営メンバーとしてログインしているときだけ表示する。
const pages = [
  { to: "/check", label: "活動一覧", icon: "calendar", organizer: false },
  { to: "/register", label: "日程登録", icon: "calendar-plus", organizer: true },
  { to: "/adjust", label: "日程調整", icon: "calendar-edit", organizer: true },
] as const;

function HeaderLink({ to, label, icon }: Pick<(typeof pages)[number], "to" | "label" | "icon">) {
  const link = useAppLink(to);
  const current = useMatch(to) !== null;
  const detail = useMatch("/activities/:id") !== null;

  return (
    <THeaderLink
      {...link}
      tone="rose"
      aria-current={current ? "page" : undefined}
      active={detail && to === "/check" ? true : undefined}
    >
      <TIcon name={icon} size={20} />
      {label}
    </THeaderLink>
  );
}

function LoginLink() {
  const link = useAppLink("/login");
  return (
    <THeaderLink {...link} tone="rose">
      <TIcon name="login" size={20} aria-hidden="true" />
      ログイン
    </THeaderLink>
  );
}

type HeaderProps = { organizer?: boolean; showLogout?: boolean; showLogin?: boolean };

export function Header({ organizer = false, showLogout = false, showLogin = false }: HeaderProps) {
  const login = useMatch("/login") !== null;

  return (
    <THeader className={login ? "app-header login-header" : "app-header"} rowLabels={{ 2: "画面メニュー" }}>
      <THeaderSection position="left" className="app-brand-row">
        <span className="app-brand-icon">
          {login
            ? <img src="/scheduling-icons/calendar-check.svg" alt="" width={24} height={24} />
            : <TIcon name="calendar-check" size={20} />}
        </span>
        <span>対面活動 bot</span>
      </THeaderSection>
      {showLogout && (
        <THeaderSection position="right" className="app-logout-row">
          <LogoutButton placement="header" />
        </THeaderSection>
      )}
      {showLogin && !showLogout && !login && (
        <THeaderSection position="right" className="app-logout-row">
          <LoginLink />
        </THeaderSection>
      )}
      {!login && (
        <THeaderSection position="left" row={2} className="app-nav-row">
          <nav aria-label="画面メニュー">
            {pages
              .filter((page) => organizer || !page.organizer)
              .map(({ to, label, icon }) => <HeaderLink key={to} to={to} label={label} icon={icon} />)}
          </nav>
        </THeaderSection>
      )}
    </THeader>
  );
}
