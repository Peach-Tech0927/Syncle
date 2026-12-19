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

test("login never navigates to an arbitrary return URL", async ({ page }) => {
  for (const returnTo of ["https://example.com", "//example.com", "/register/../other", "/login"]) {
    await page.goto("/login?" + new URLSearchParams({ returnTo }));
    await expect(page.getByRole("link", { name: /Cloudflare Access/ })).toHaveAttribute("href", "/adjust");
  }
});
