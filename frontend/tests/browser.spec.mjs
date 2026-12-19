import { createRequire } from "node:module";
import { expect, test } from "@playwright/test";

const require = createRequire(import.meta.url);
const appName = "対面活動自動化 bot";

test("activity list navigates by month and returns from activity detail in the SPA", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2027-02-19T12:00:00+09:00"));
  await page.goto("/check?month=2027-03");
  await expect(page.getByRole("heading", { name: "2027年3月" })).toBeVisible();
  const previousMonth = page.getByRole("button", { name: "前の月" });
  const thisMonth = page.getByRole("button", { name: "今月に戻る" });
  const nextMonth = page.getByRole("button", { name: "次の月" });
  await previousMonth.focus();
  await page.keyboard.press("Tab");
  await expect(thisMonth).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(nextMonth).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "2027年4月" })).toBeVisible();
  await expect(page).toHaveURL(/month=2027-04$/);

  await previousMonth.click();
  await expect(page.getByRole("heading", { name: "2027年3月" })).toBeVisible();
  await thisMonth.click();
  await expect(page.getByRole("heading", { name: "2027年2月" })).toBeVisible();

  await page.evaluate(() => { document.documentElement.dataset.spaNavigation = "active"; });
  await page.getByRole("link", { name: /教室未定の対面活動/ }).click();
  await expect(page).toHaveURL(/\/activities\/act_no_room\?date=2027-02-01$/);
  await expect(page.getByRole("heading", { name: "活動詳細" })).toBeVisible();
  await expect(page.getByText("00:30〜02:00")).toBeVisible();
  await page.getByRole("link", { name: "閉じる" }).click();
  await expect(page).toHaveURL(/\/check\?month=2027-02$/);
  // 未ログインでは運営向けメニューを出さず、直接開いた場合はログインへ案内する。
  await expect(page.getByRole("link", { name: "日程登録" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "日程調整" })).toHaveCount(0);
  await expect(page.locator("html")).toHaveAttribute("data-spa-navigation", "active");
  await page.goto("/register");
  await expect(page.getByRole("heading", { name: "運営ログイン" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "日程を登録する" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Cloudflare Access/ })).toHaveAttribute("href", "/register");
});

test("mobile activity list shows the agenda and links to a directly accessible weekend event", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.clock.setFixedTime(new Date("2027-02-19T12:00:00+09:00"));
  await page.goto("/check?month=2027-02");
  await expect(page.getByRole("list", { name: "平日の予定" })).toBeVisible();
  await expect(page.getByRole("table", { name: "平日の予定" })).toBeHidden();
  const event = page.getByRole("link", { name: /地域交流フェスティバル/ });
  await expect(event).toContainText("2027年3月1日（月）");
  await event.click();
  await expect(page).toHaveURL(/\/activities\/evt_multi_day\?date=2027-02-28$/);
  await expect(page.getByRole("heading", { name: "地域交流フェスティバル" })).toBeVisible();
  await page.reload();
  await expect(page.getByText("会場の正面入口に集合してください。")).toBeVisible();
  await page.getByRole("link", { name: "閉じる" }).click();
  await expect(page.getByRole("heading", { name: "2027年2月" })).toBeVisible();
  await page.getByRole("button", { name: "次の月" }).click();
  await expect(page.getByText("今月の土日の活動はありません。")).toBeVisible();
});

test("Worker serves the activity list and the PWA registers its Service Worker", async ({ page }) => {
  const response = await page.goto("/check?month=2027-02");
  expect(response.status()).toBe(200);
  await expect(page.getByRole("heading", { name: "2027年2月" })).toBeVisible();

  const manifestLink = page.locator('link[rel="manifest"]');
  await expect(manifestLink).toHaveAttribute("href", "/manifest.webmanifest");
  const manifest = await page.request.get("/manifest.webmanifest");
  expect(manifest.status()).toBe(200);
  expect(await manifest.json()).toMatchObject({
    name: appName,
    start_url: "/",
    display: "standalone",
    icons: expect.arrayContaining([
      expect.objectContaining({ src: "/icon-192.png", sizes: "192x192" }),
      expect.objectContaining({ src: "/icon-512.png", sizes: "512x512" }),
    ]),
  });

  for (const size of [192, 512]) {
    const dimensions = await page.evaluate(async (src) => {
      const icon = new Image();
      icon.src = src;
      await icon.decode();
      return [icon.naturalWidth, icon.naturalHeight];
    }, `/icon-${size}.png`);
    expect(dimensions).toEqual([size, size]);
  }

  await expect.poll(() => page.evaluate(() => {
    const worker = navigator.serviceWorker.controller;
    return worker && { path: new URL(worker.scriptURL).pathname, state: worker.state };
  })).toEqual({ path: "/sw.js", state: "activated" });
});

test("Swagger UI renders the Worker schema and can execute the health check", async ({ page }) => {
  // Use the same Swagger UI major version as FastAPI without depending on CDN availability.
  const swaggerCDN = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@5";
  for (const [file, contentType] of [["swagger-ui-bundle.js", "text/javascript"], ["swagger-ui.css", "text/css"]]) {
    await page.route(`${swaggerCDN}/${file}`, (route) => route.fulfill({
      path: require.resolve(`swagger-ui-dist/${file}`),
      contentType,
    }));
  }

  const response = await page.goto("/docs");
  expect(response.status()).toBe(200);
  await expect(page.locator("#swagger-ui").getByRole("heading", { name: new RegExp(`^${appName}`) })).toBeVisible();
  const activityList = page.locator(".opblock").filter({
    has: page.locator('.opblock-summary-path[data-path="/api/activities"]'),
  });
  await expect(activityList.getByText("月間活動一覧を取得", { exact: true })).toBeVisible();

  const health = page.locator(".opblock").filter({
    has: page.locator('.opblock-summary-path[data-path="/health"]'),
  });
  await health.getByRole("button", { name: /GET.*\/health/ }).click();
  await health.getByRole("button", { name: "Try it out" }).click();
  const healthResponse = page.waitForResponse((response) => new URL(response.url()).pathname === "/health");
  await health.getByRole("button", { name: "Execute" }).click();
  expect((await healthResponse).status()).toBe(200);
  await expect(health.locator(".live-responses-table")).toContainText('"ok"');

  const me = page.locator(".opblock").filter({
    has: page.locator('.opblock-summary-path[data-path="/api/me"]'),
  });
  await me.getByRole("button", { name: /GET.*\/api\/me/ }).click();
  await expect(me).toContainText("permissions.access_scheduling");
  await me.getByRole("button", { name: "Try it out" }).click();
  await me.getByRole("button", { name: "Execute" }).click();
  await expect(me.locator(".live-responses-table")).toContainText("401");
  await expect(me.locator(".live-responses-table")).toContainText("unauthenticated");

  const publish = page.locator(".opblock").filter({
    has: page.locator('.opblock-summary-path[data-path="/api/organizer/activities"]'),
  });
  await publish.getByRole("button", { name: /POST.*\/api\/organizer\/activities/ }).click();
  await expect(publish).toContainText("register_google_calendar");
  await expect(publish.locator(".responses-table")).toContainText("201");
  await publish.getByRole("button", { name: "Try it out" }).click();
  await expect(publish.locator("textarea")).toHaveValue(/"register_google_calendar": true/);
  await publish.getByRole("button", { name: "Execute" }).click();
  await expect(publish.locator(".live-responses-table")).toContainText("401");
  await expect(publish.locator(".live-responses-table")).toContainText("unauthenticated");
});

test("activity list shows school holiday class days in the weekday calendar", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2027-02-19T12:00:00+09:00"));
  await page.goto("/check?month=2027-04");
  const note = page.locator(".weekday-panel .calendar-school-note").filter({ hasText: "祝日授業日(昭和の日)" }).first();
  await expect(note).toBeVisible();
});
