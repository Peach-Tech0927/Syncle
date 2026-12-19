import { useEffect, type ReactNode } from "react";
import { Links, Outlet, Scripts } from "react-router";
import "tokiwagi-ui/card.css";
import "tokiwagi-ui/header.css";
import "tokiwagi-ui/link-button.css";
import "tokiwagi-ui/link.css";
import "tokiwagi-ui/text.css";
import { Header } from "./components/Header";
import "./app.css";

export function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="ja">
      <head>
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>対面活動自動化 bot</title>
        <link rel="manifest" href="/manifest.webmanifest" />
        <link rel="icon" href="/icon-192.png" />
        <link rel="apple-touch-icon" href="/icon-192.png" />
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

  return (
    <>
      <Header />
      <Outlet />
    </>
  );
}
