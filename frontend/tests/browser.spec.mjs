import { createRequire } from "node:module";
import { expect, test } from "@playwright/test";

const require = createRequire(import.meta.url);
const appName = "対面活動自動化 bot";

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
