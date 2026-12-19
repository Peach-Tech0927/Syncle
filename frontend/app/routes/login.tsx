import { Link, useLocation, useSearchParams } from "react-router";
import { TCard, TCardTitle, TLinkButton } from "tokiwagi-ui/react";
import { accessOrigin } from "../utils/organizer";
import "./login.css";

function loginDestination(value: string | null) {
  // 外部URLや別のパスへ誘導できないよう、運営画面のパスだけを許可する。
  return value && /^\/(register|adjust)(?:[?#].*)?$/.test(value) ? value : "/adjust";
}

export default function Login() {
  const [params] = useSearchParams();
  const { state } = useLocation();
  const destination = loginDestination(params.get("returnTo"));
  const page = destination.startsWith("/register") ? "日程登録" : "日程調整";
  const forbidden = state?.access === "forbidden";
  const failed = state?.access === "error";

  return (
    <main className="login-page" aria-labelledby="login-title">
      <div className="login-heading">
        <h1 id="login-title">運営ログイン</h1>
        <span className="login-badge">
          <img src="/scheduling-icons/lock.svg" alt="" width={16} height={16} />
          運営向け
        </span>
      </div>
      <TCard as="section" className="surface-card login-card">
        {forbidden ? (
          <>
            <div role="alert">
              <TCardTitle as="h2">運営権限がありません</TCardTitle>
              <p>このアカウントでは{page}を利用できません。運営メンバーとして登録したアカウントでログインし直してください。</p>
            </div>
            <TLinkButton href="/cdn-cgi/access/logout" tone="neutral-0" weight="bold">
              ログアウトする
            </TLinkButton>
          </>
        ) : failed ? (
          <>
            <div role="alert">
              <TCardTitle as="h2">運営権限を確認できませんでした</TCardTitle>
              <p>通信環境を確認して、もう一度お試しください。</p>
            </div>
            <TLinkButton href={destination} tone="neutral-0" weight="bold">再試行</TLinkButton>
          </>
        ) : (
          <>
            <div>
              <TCardTitle as="h2">メールアドレスでログイン</TCardTitle>
              <p>次の画面で運営に登録したメールアドレスを入力してください。メールに届く確認コードを入力すると、{page}に進みます。</p>
            </div>
            {/* SPA 内の遷移ではなく、保護された URL をブラウザーで開いて Access を開始する。 */}
            <TLinkButton href={accessOrigin + destination} tone="rose" weight="bold">
              Cloudflare Access でログイン
            </TLinkButton>
          </>
        )}
      </TCard>
      <Link className="login-back" to="/check">活動一覧に戻る</Link>
    </main>
  );
}
