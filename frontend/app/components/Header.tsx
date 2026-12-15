import { NavLink } from "react-router";

const linkStyle = ({ isActive }: { isActive: boolean }) => ({
  textDecoration: isActive ? "underline" : "none",
});

export function Header() {
  return (
    <header>
      <p>対面活動 bot</p>
      <nav style={{ display: "flex", gap: "16px" }}>
        <NavLink to="/check" style={linkStyle}>
          活動一覧
        </NavLink>
        <NavLink to="/register" style={linkStyle}>
          日程登録
        </NavLink>
        <NavLink to="/adjust" style={linkStyle}>
          日程調整
        </NavLink>
      </nav>
    </header>
  );
}
