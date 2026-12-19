import { useId, useRef } from "react";
import { useMatch } from "react-router";
import { TButton, THeaderButton, TIcon } from "tokiwagi-ui/react";
import { logout } from "../utils/organizer";
import "./logout.css";

export function LogoutButton({ placement }: { placement: "header" | "forbidden" }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const open = () => dialog.current?.showModal();
  // 入力内容が失われる注意は、入力のある運営画面でだけ出す。
  const register = useMatch("/register") !== null;
  const adjust = useMatch("/adjust") !== null;
  const unsaved = placement === "header" && (register || adjust);

  return (
    <>
      {placement === "header" ? (
        <THeaderButton type="button" aria-haspopup="dialog" onClick={open}>
          <TIcon name="logout" size={20} aria-hidden="true" />
          ログアウト
        </THeaderButton>
      ) : (
        <TButton type="button" className="login-logout" tone="neutral-0" weight="bold"
          aria-haspopup="dialog" onClick={open}>
          ログアウトする
        </TButton>
      )}
      <dialog ref={dialog} className="logout-dialog" aria-labelledby={titleId} aria-describedby={descriptionId}>
        <h2 id={titleId}><TIcon name="logout" size={20} aria-hidden="true" />ログアウトしますか？</h2>
        <div id={descriptionId}>
          {unsaved && <p>保存していない入力内容は失われます。</p>}
          <p>同じ Cloudflare Access チームの他のアプリからもログアウトします。</p>
        </div>
        <div className="logout-actions">
          <TButton type="button" size="sm" tone="neutral-0" onClick={() => dialog.current?.close()}>
            キャンセル
          </TButton>
          <TButton type="button" size="sm" tone="rose" onClick={logout}>
            ログアウトする
          </TButton>
        </div>
      </dialog>
    </>
  );
}
