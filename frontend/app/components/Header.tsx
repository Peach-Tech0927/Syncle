import { useMatch } from "react-router";
import { THeader, THeaderLink, THeaderSection, TIcon } from "tokiwagi-ui/react";
import { useAppLink } from "../utils/navigation";

const pages = [
  { to: "/check", label: "活動一覧", icon: "calendar" },
  { to: "/register", label: "日程登録", icon: "calendar-plus" },
  { to: "/adjust", label: "日程調整", icon: "calendar-edit" },
] as const;

function HeaderLink({ to, label, icon }: (typeof pages)[number]) {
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

export function Header() {
  return (
    <THeader className="app-header" rowLabels={{ 2: "画面メニュー" }}>
      <THeaderSection position="left" className="app-brand-row">
        <span className="app-brand-icon">
          <TIcon name="calendar-check" size={20} />
        </span>
        <span>対面活動 bot</span>
      </THeaderSection>
      <THeaderSection position="left" row={2} className="app-nav-row">
        <nav aria-label="画面メニュー">
          {pages.map((page) => <HeaderLink key={page.to} {...page} />)}
        </nav>
      </THeaderSection>
    </THeader>
  );
}
