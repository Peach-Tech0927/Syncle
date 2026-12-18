import { useEffect, useState, type ReactNode } from "react";
import { useLocation } from "react-router";

export function OrganizerGate({ children }: { children: ReactNode }) {
  const [authState, setAuthState] = useState("login");
  const location = useLocation();

  //   useEffect(() => {
  //   fetch("/api/me").then((res) => {
  //     if (res.status === 401) setAuthState("login");
  //     else if (res.status === 403) setAuthState("forbidden");
  //     else if (res.status === 200) {
  //       res.json().then((data) => {
  //         if (data.permissions.access_scheduling) setAuthState("ok");
  //         else setAuthState("forbidden");
  //       });
  //     } else setAuthState("error");
  //   });
  //   }, []);

  if (authState === "loading") return <p>確認中…</p>;
  // 未ログイン画面
  if (authState === "login")
    return (
      <div>
        <div
          style={{
            display: "flex",
            gap: "8px",
            alignItems: "center",
          }}
        >
          <h1>運営ログイン</h1>
          <p
            style={{
              backgroundColor: "#F3F3F4",
              border: "1px radius #F3F3F4",
              borderRadius: "3px",
            }}
          >
            🔒運営向け
          </p>
        </div>
        <p>運営メンバーとして登録したメールアドレスでログインしてください。</p>
        <a href={location.pathname}>ログインする</a>
      </div>
    );
  //権限無し
  if (authState === "forbidden")
    return (
      <div>
        <div
          style={{
            display: "flex",
            gap: "8px",
            alignItems: "center",
          }}
        >
          <h1>運営ログイン</h1>
          <p
            style={{
              backgroundColor: "#F3F3F4",
              border: "1px radius #F3F3F4",
              borderRadius: "3px",
            }}
          >
            🔒運営向け
          </p>
        </div>
        <p style={{ fontWeight: "bold", fontSize: "17px" }}>
          運営権限がありません
        </p>
        <p style={{ color: "#686873" }}>
          運営メンバーとして登録されたメールアドレスでログインしてください
        </p>
        <a href="/cdn-cgi/access/logout" style={{ color: "black" }}>
          メール入力に戻る
        </a>
      </div>
    );
  // 認証成功
  if (authState === "ok") return children;
  return (
    <p>
      読み込みに失敗しました。
      <br />
      時間をおいて開き直してください。
    </p>
  );
}
