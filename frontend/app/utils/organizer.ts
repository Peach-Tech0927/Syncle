export const sessionExpired = "organizer-session-expired";

// 開発サーバーから実際のメール認証を試す場合も、Access の Cookie は本番ホストだけで扱う。
export const accessOrigin = import.meta.env.DEV && import.meta.env.VITE_ACCESS_ORIGIN
  ? new URL(import.meta.env.VITE_ACCESS_ORIGIN).origin
  : "";

const pendingLogout = "organizer-logout-pending";

export function logout() {
  const origin = accessOrigin || window.location.origin;
  const url = new URL("/cdn-cgi/access/logout", origin);
  url.searchParams.set("returnTo", new URL("/check", origin).href);
  try {
    sessionStorage.setItem(pendingLogout, "1");
  } catch {
    // ストレージが無効でも Access のログアウトは実行する。
  }
  window.location.replace(url.href);
}

// Access から戻ったタブでだけ、ログアウトが反映されたことを確認する。
export function confirmPendingLogout(signal: AbortSignal) {
  try {
    if (!sessionStorage.getItem(pendingLogout)) return null;
    sessionStorage.removeItem(pendingLogout);
  } catch {
    return null;
  }
  return checkOrganizerAccess(signal).then((access) => access === "login").catch(() => false);
}

export async function organizerFetch(path: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  // Access にセッション切れを 401 で返すよう伝え、ログイン画面への転送もここで止める。
  headers.set("X-Requested-With", "XMLHttpRequest");
  const response = await fetch(path, {
    ...init, headers, credentials: "same-origin", cache: "no-store", redirect: "manual",
  });
  if (response.status === 401 || response.type === "opaqueredirect") {
    if (path !== "/api/me") window.dispatchEvent(new Event(sessionExpired));
    return new Response(null, { status: 401 });
  }
  return response;
}

export type OrganizerAccess = "allowed" | "login" | "forbidden" | "error";

export async function checkOrganizerAccess(signal: AbortSignal): Promise<OrganizerAccess> {
  if (accessOrigin) return "login";
  const response = await organizerFetch("/api/me", { signal });
  if (response.status === 401) return "login";
  if (response.status === 403) return "forbidden";
  if (!response.ok) return "error";

  const identity = await response.json();
  const permission = identity?.permissions?.access_scheduling;
  if (typeof permission !== "boolean") return "error";
  return permission ? "allowed" : "forbidden";
}
