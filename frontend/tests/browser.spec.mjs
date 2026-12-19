import { createRequire } from "node:module";
import { expect, test } from "@playwright/test";

const require = createRequire(import.meta.url);
const appName = "対面活動自動化 bot";

test("activity list navigates by month and returns from activity detail in the SPA", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-11-19T12:00:00+09:00"));
  await page.goto("/check?month=2026-12");
  await expect(page.getByRole("heading", { name: "2026年12月" })).toBeVisible();
  const previousMonth = page.getByRole("button", { name: "前の月" });
  const thisMonth = page.getByRole("button", { name: "今月に戻る" });
  const nextMonth = page.getByRole("button", { name: "次の月" });
  await previousMonth.focus();
  await page.keyboard.press("Tab");
  await expect(thisMonth).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(nextMonth).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "2027年1月" })).toBeVisible();
  await expect(page).toHaveURL(/month=2027-01$/);

  await previousMonth.click();
  await expect(page.getByRole("heading", { name: "2026年12月" })).toBeVisible();
  await thisMonth.click();
  await expect(page.getByRole("heading", { name: "2026年11月" })).toBeVisible();

  await page.evaluate(() => { document.documentElement.dataset.spaNavigation = "active"; });
  const activity = page.getByRole("link", { name: /9号館405号室/ }).first();
  await activity.click();
  await expect(page).toHaveURL(/\/activities\/act-1\?date=2026-11-02$/);
  await expect(page.getByRole("heading", { name: "活動詳細" })).toBeVisible();
  await page.getByRole("link", { name: "閉じる" }).click();
  await expect(page).toHaveURL(/\/check\?month=2026-11$/);
  await page.getByRole("link", { name: "日程登録" }).click();
  await expect(page.getByRole("heading", { name: "日程を登録する" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("link", { name: "日程登録" })).toHaveAttribute("aria-current", "page");
  await expect(page.locator("html")).toHaveAttribute("data-spa-navigation", "active");
});

test("mobile activity list shows the agenda and links to a directly accessible weekend event", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.clock.setFixedTime(new Date("2026-11-19T12:00:00+09:00"));
  await page.goto("/check?month=2026-11");
  await expect(page.getByRole("list", { name: "平日の予定" })).toBeVisible();
  await expect(page.getByRole("table", { name: "平日の予定" })).toBeHidden();
  await page.getByRole("link", { name: /欅祭/ }).click();
  await expect(page).toHaveURL(/\/activities\/act-2\?date=2026-11-21$/);
  await expect(page.getByRole("heading", { name: "欅祭" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("list", { name: "開催日程" })).toContainText("〜22日（日）");
  await page.getByRole("link", { name: "閉じる" }).click();
  await expect(page.getByRole("heading", { name: "2026年11月" })).toBeVisible();
  await page.getByRole("button", { name: "次の月" }).click();
  await expect(page.getByText("今月の土日の活動はありません。")).toBeVisible();
});

test("Worker serves the home page and the PWA registers its Service Worker", async ({ page }) => {
  const response = await page.goto("/");
  expect(response.status()).toBe(200);
  await expect(page.getByRole("heading", { name: appName })).toBeVisible();
  await expect(page.getByText("開発環境が起動しました。")).toBeVisible();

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
});
