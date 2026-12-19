import { useEffect, type ReactNode } from "react";
import { Links, Outlet, Scripts } from "react-router";
import "tokiwagi-ui/card.css";
import "tokiwagi-ui/header.css";
import "tokiwagi-ui/link-button.css";
import "tokiwagi-ui/link.css";
import "tokiwagi-ui/text.css";
import "./app.css";

export function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="ja">
      <head>
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>Syncle</title>
        <meta name="description" content="対面活動の日程調整と Discord への通知を自動化するサークル運営アプリです。" />
        <meta name="application-name" content="Syncle" />
        <meta name="apple-mobile-web-app-title" content="Syncle" />
        <meta name="theme-color" content="#211e4d" />
        <meta property="og:type" content="website" />
        <meta property="og:site_name" content="Syncle" />
        <meta property="og:title" content="Syncle" />
        <meta property="og:description" content="対面活動の日程調整と Discord への通知を自動化するサークル運営アプリです。" />
        <meta property="og:locale" content="ja_JP" />
        <meta name="twitter:card" content="summary" />
        <link rel="manifest" href="/manifest.webmanifest" />
        <link rel="icon" href="/favicon.ico" sizes="48x48" />
        <link rel="icon" href="/icon-192.png" type="image/png" sizes="192x192" />
        <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
        <Links />
      </head>
      <body>
        {children}
        <Scripts />
      </body>
    </html>
  );
}

export function HydrateFallback() {
  return <p>読み込み中…</p>;
}

export default function App() {
  useEffect(() => {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch((error: unknown) => {
        console.error("Service Worker の登録に失敗しました", error);
      });
    }
  }, []);

  return <Outlet />;
}
