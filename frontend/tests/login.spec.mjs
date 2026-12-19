import { expect, test } from "@playwright/test";

test.use({ serviceWorkers: "block", viewport: { width: 390, height: 844 } });

const identity = { email: "organizer@example.com", permissions: { access_scheduling: true } };

test("an Access redirect leads to login, then returns to the selected registration tab and month", async ({ page }) => {
  let authenticated = false;
  const meRequests = [];
  const candidateRequests = [];
  await page.route("**/api/me", (route) => {
    meRequests.push(route.request().headers()["x-requested-with"]);
    return authenticated
      ? route.fulfill({ json: identity })
      : route.fulfill({ status: 302, headers: { location: "/access-prompt" } });
  });
  await page.route("**/api/organizer/activity-candidates?*", (route) => {
    candidateRequests.push(new URL(route.request().url()).searchParams.get("month"));
    return route.fulfill({ json: { items: [] } });
  });
  const target = "/register?tab=event&month=2027-01";
  await page.goto(target);
  const login = page.getByRole("link", { name: /Cloudflare Access/ });
  await expect(login).toHaveAttribute("href", target);
  await expect(page.getByRole("heading", { name: "運営ログイン" })).toBeVisible();
  await expect(page.getByRole("button", { name: /ログアウト/ })).toHaveCount(0);
  await expect(page.getByRole("tab")).toHaveCount(0);
  await expect(page.getByRole("navigation")).toHaveCount(0);
  expect(candidateRequests).toEqual([]);
  expect(await page.locator("body").evaluate((body) => body.scrollWidth)).toBeLessThanOrEqual(390);

  authenticated = true;
  await login.click();
  await expect(page).toHaveURL(target);
  await expect(page.getByRole("tab", { name: "イベント" })).toHaveAttribute("aria-selected", "true");
  await expect.poll(() => candidateRequests).toEqual(["2027-01"]);
  expect(meRequests).toEqual(["XMLHttpRequest", "XMLHttpRequest"]);
});

test("unregistered users can log out or return to the public list without loading registration data", async ({ page }) => {
  await page.route("**/api/me", (route) => route.fulfill({ status: 403 }));
  await page.goto("/register");
  await expect(page.getByRole("alert")).toContainText("運営権限がありません");
  await expect(page.getByRole("banner").getByRole("button", { name: /ログアウト/ })).toHaveCount(0);
  await page.getByRole("button", { name: "ログアウトする" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("同じ Cloudflare Access チーム");
  await expect(dialog).not.toContainText("入力内容");
  await dialog.getByRole("button", { name: "キャンセル" }).click();
  await expect(page.getByRole("tab")).toHaveCount(0);
  await page.getByRole("link", { name: "活動一覧に戻る" }).click();
  await expect(page).toHaveURL(/\/check/);
});

test("invalid permission data fails closed and retry checks the selected page again", async ({ page }) => {
  let calls = 0;
  await page.route("**/api/me", (route) => ++calls === 1
    ? route.fulfill({ json: { permissions: { access_scheduling: "true" } } })
    : route.fulfill({ status: 401 }));
  await page.goto("/adjust?cycle=sch_202701");
  await expect(page.getByRole("alert")).toContainText("運営権限を確認できませんでした");
  await expect(page.getByRole("combobox")).toHaveCount(0);
  await page.getByRole("link", { name: "再試行" }).click();
  await expect(page.getByRole("link", { name: /Cloudflare Access/ })).toHaveAttribute("href", "/adjust?cycle=sch_202701");
  expect(calls).toBe(2);
});

test("an expired session closes the organizer view and preserves the cycle link", async ({ page }) => {
  await page.route("**/api/me", (route) => route.fulfill({ json: identity }));
  await page.route("**/api/scheduling/sch_202701", (route) => route.fulfill({ status: 401 }));
  await page.goto("/adjust?cycle=sch_202701");
  await expect(page.getByRole("link", { name: /Cloudflare Access/ })).toHaveAttribute("href", "/adjust?cycle=sch_202701");
  await expect(page.getByRole("combobox")).toHaveCount(0);
});

for (const [label, response] of [["logged out", { status: 401 }], ["unverifiable", { status: 500 }]]) {
  test(`${label} visitors see only the activity list in the menu`, async ({ page }) => {
    await page.route("**/api/me", (route) => route.fulfill(response));
    const verification = page.waitForResponse("**/api/me");
    await page.goto("/check");
    await verification;
    const menu = page.getByRole("navigation", { name: "画面メニュー" });
    await expect(menu.getByRole("link", { name: "活動一覧" })).toBeVisible();
    await expect(menu.getByRole("link")).toHaveCount(1);
    await page.getByRole("banner").getByRole("link", { name: "ログイン", exact: true }).click();
    await expect(page.getByRole("heading", { name: "運営ログイン" })).toBeVisible();
  });
}

test("signed-in members without organizer permission can log out from the public list", async ({ page }) => {
  await page.route("**/api/me", (route) => route.fulfill({ status: 403 }));
  await page.goto("/check");
  const banner = page.getByRole("banner");
  await banner.getByRole("button", { name: "ログアウト" }).click();
  const dialog = page.getByRole("dialog", { name: "ログアウトしますか？" });
  await expect(dialog).toContainText("他のアプリからもログアウト");
  await expect(dialog).not.toContainText("入力内容");
  await expect(banner.getByRole("link", { name: "ログイン", exact: true })).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "画面メニュー" }).getByRole("link")).toHaveCount(1);
});

test("login never navigates to an arbitrary return URL", async ({ page }) => {
  for (const returnTo of ["https://example.com", "//example.com", "/register/../other", "/login"]) {
    await page.goto("/login?" + new URLSearchParams({ returnTo }));
    await expect(page.getByRole("link", { name: /Cloudflare Access/ })).toHaveAttribute("href", "/adjust");
  }
});

for (const width of [390, 1280]) {
  test(`organizer can cancel or confirm logout and history rechecks access at ${width}px`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 844 });
    let authenticated = true;
    let checks = 0;
    let candidates = 0;
    const logouts = [];
    await page.route("**/api/me", (route) => {
      checks++;
      return authenticated ? route.fulfill({ json: identity }) : route.fulfill({ status: 401 });
    });
    await page.route("**/api/organizer/activity-candidates?*", (route) => {
      candidates++;
      return route.fulfill({ json: { items: [] } });
    });
    // ローカル Worker の手前で Access によるセッション終了と公開画面への転送を再現する。
    const destination = new URL("/check", baseURL).href;
    await page.route("**/cdn-cgi/access/logout*", (route) => {
      const request = route.request();
      logouts.push({ url: request.url(), navigation: request.isNavigationRequest() });
      authenticated = false;
      return route.fulfill({ status: 302, headers: { location: destination } });
    });

    const logout = page.getByRole("banner").getByRole("button", { name: "ログアウト" });
    const dialog = page.getByRole("dialog", { name: "ログアウトしますか？" });
    await page.goto("/check");
    await expect(page.getByRole("link", { name: "日程登録" })).toBeVisible();
    await expect(logout).toBeVisible();
    await expect(page.getByRole("link", { name: "ログイン", exact: true })).toHaveCount(0);
    expect(checks).toBe(1);
    await page.getByRole("link", { name: "日程登録" }).click();
    await page.getByRole("tab", { name: "イベント" }).click();
    const title = page.getByLabel("イベント名");
    await title.fill("冬の交流会");
    await expect(logout).toBeInViewport({ ratio: 1 });
    const box = await logout.boundingBox();
    expect(box.x).toBeGreaterThan(width / 2);
    expect(box.height).toBeGreaterThanOrEqual(44);
    await logout.click();
    await expect(dialog).toContainText("保存していない入力内容");
    await expect(dialog).toContainText("他のアプリからもログアウト");
    const cancel = dialog.getByRole("button", { name: "キャンセル" });
    await expect(cancel).toBeFocused();
    await expect(dialog).toBeInViewport({ ratio: 1 });
    await cancel.click();
    await expect(logout).toBeFocused();
    await expect(title).toHaveValue("冬の交流会");
    await logout.click();
    await page.keyboard.press("Escape");
    await expect(dialog).toBeHidden();
    await expect(title).toHaveValue("冬の交流会");
    expect(logouts).toEqual([]);
    expect(checks).toBe(2);

    await logout.click();
    await dialog.getByRole("button", { name: "ログアウトする" }).click();
    await expect(page).toHaveURL(destination);
    await expect(page.getByRole("status").filter({ hasText: "ログアウトしました" })).toBeVisible();
    expect(logouts).toEqual([{
      url: new URL("/cdn-cgi/access/logout?returnTo=" + encodeURIComponent(destination), baseURL).href,
      navigation: true,
    }]);
    await expect(logout).toHaveCount(0);
    await expect(page.getByRole("banner").getByRole("link", { name: "ログイン", exact: true })).toBeVisible();
    expect(checks).toBe(4);
    await page.goBack();
    await expect(page.getByRole("heading", { name: "運営ログイン" })).toBeVisible();
    await expect(title).toHaveCount(0);
    await expect(logout).toHaveCount(0);
    expect(candidates).toBe(1);
    await page.getByRole("link", { name: "活動一覧に戻る" }).click();
    await expect(page.getByRole("heading", { name: /年.*月/ }).first()).toBeVisible();
    await expect(page.getByText("ログアウトしました")).toHaveCount(0);
    await expect(page.getByRole("link", { name: "活動一覧" })).toBeVisible();
    await expect(page.getByRole("link", { name: "日程登録" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "日程調整" })).toHaveCount(0);
  });
}

test("adjustment only shows logout after authorization and does not claim success for a valid session", async ({ page }) => {
  let allow;
  const pending = new Promise((resolve) => { allow = resolve; });
  await page.route("**/api/me", async (route) => {
    await pending;
    return route.fulfill({ json: identity });
  });
  await page.route("**/api/scheduling/*", (route) => route.fulfill({ status: 503 }));
  await page.route("**/cdn-cgi/access/logout*", (route) => route.fulfill({
    status: 302, headers: { location: "/check" },
  }));
  await page.goto("/adjust?cycle=sch_202701");
  const logout = page.getByRole("button", { name: "ログアウト", exact: true });
  await expect(page.getByRole("status")).toContainText("運営権限を確認しています");
  await expect(logout).toHaveCount(0);
  allow();
  await logout.click();
  await page.getByRole("dialog").getByRole("button", { name: "ログアウトする" }).click();
  await expect(page.getByRole("alert")).toContainText("ログアウトを確認できませんでした");
  await expect(page.getByText("ログアウトしました")).toHaveCount(0);
});

test("a failed logout check does not block the public list or report success", async ({ page }) => {
  await page.route("**/api/me", (route) => route.fulfill({ status: 403 }), { times: 1 });
  await page.goto("/register");
  await page.getByRole("button", { name: "ログアウトする" }).click();
  const verification = page.waitForRequest("**/api/me");
  let finish;
  const pending = new Promise((resolve) => { finish = resolve; });
  await page.route("**/api/me", async (route) => {
    await pending;
    return route.abort();
  });
  await page.route("**/cdn-cgi/access/logout*", (route) => route.fulfill({
    status: 302, headers: { location: "/check" },
  }));
  await page.getByRole("dialog").getByRole("button", { name: "ログアウトする" }).click();
  await verification;
  await expect(page.getByRole("heading", { name: /年.*月/ }).first()).toBeVisible();
  await expect(page.getByText("ログアウトしました")).toHaveCount(0);
  finish();
  await expect(page.getByRole("alert")).toContainText("ログアウトを確認できませんでした");
  await expect(page.getByText("ログアウトしました")).toHaveCount(0);
});
