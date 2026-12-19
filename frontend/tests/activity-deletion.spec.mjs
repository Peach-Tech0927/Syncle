import { expect, test } from "@playwright/test";

test.use({ serviceWorkers: "block", viewport: { width: 390, height: 844 } });

const identity = { email: "organizer@example.com", permissions: { access_scheduling: true } };
const activity = {
  id: "act_delete_target",
  kind: "activity",
  title: "2027年2月の対面活動",
  status: "confirmed",
  location: { venue: "9", room: "405" },
  occurrences: [{
    date: "2027-02-22",
    starts_at: "2027-02-22T17:00:00+09:00",
    ends_at: "2027-02-22T20:00:00+09:00",
  }],
  description: null,
  participant_note: null,
  official_event_url: null,
  google_calendar: null,
};
const detailUrl = `/activities/${activity.id}?date=2027-02-22`;

// remove は DELETE への応答の状態コードを返す。204 なら以後の取得で予定を返さない。
async function mockActivity(page, { me, remove = async () => 204 }) {
  let deleted = false;
  const deletions = [];
  const lists = [];
  await page.route("**/api/me", me);
  await page.route(`**/api/activities/${activity.id}`, (route) => deleted
    ? route.fulfill({ status: 404, json: { error: { code: "not_found", message: "指定されたデータが見つかりません。" } } })
    : route.fulfill({ json: activity }));
  await page.route("**/api/activities?*", (route) => {
    lists.push(new URL(route.request().url()).searchParams.get("month"));
    return route.fulfill({ json: {
      month: "2027-02", time_zone: "Asia/Tokyo", items: deleted ? [] : [activity], notes: [],
    } });
  });
  await page.route(`**/api/organizer/activities/${activity.id}`, async (route) => {
    deletions.push([route.request().method(), route.request().headers()["x-requested-with"]]);
    const status = await remove();
    deleted = status === 204;
    await route.fulfill(status === 204 ? { status } : {
      status, json: { error: { code: "forbidden", message: "この操作を行う権限がありません。" } },
    });
  });
  return { deletions, lists };
}

test("organizers delete an activity after confirming its title and date, then return to the month list", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2027-02-19T12:00:00+09:00"));
  let finish;
  const { deletions, lists } = await mockActivity(page, {
    me: (route) => route.fulfill({ json: identity }),
    remove: () => new Promise((resolve) => { finish = () => resolve(204); }),
  });
  await page.goto(detailUrl);
  await expect(page.getByRole("heading", { name: "活動詳細" })).toBeVisible();

  await page.getByRole("button", { name: "削除" }).click();
  const dialog = page.getByRole("dialog", { name: "対面活動を削除しますか？" });
  await expect(dialog).toContainText("2027年2月の対面活動");
  await expect(dialog).toContainText("2027年2月22日（月）");
  await dialog.getByRole("button", { name: "キャンセル" }).click();
  await expect(dialog).toBeHidden();
  expect(deletions).toEqual([]);

  await page.getByRole("button", { name: "削除" }).click();
  await dialog.getByRole("button", { name: "削除する" }).click();
  await expect(dialog.getByRole("button", { name: "削除しています" })).toBeDisabled();
  await expect(dialog.getByRole("button", { name: "キャンセル" })).toBeDisabled();
  finish();

  await expect(page).toHaveURL(/\/check\?month=2027-02$/);
  await expect(page.getByRole("heading", { name: "2027年2月" })).toBeVisible();
  await expect(page.getByRole("link", { name: /2027年2月の対面活動/ })).toHaveCount(0);
  expect(deletions).toEqual([["DELETE", "XMLHttpRequest"]]);
  expect(lists.at(-1)).toBe("2027-02");

  // 削除した予定の詳細は履歴から置き換え、直接開いても表示しない。
  await page.goto(detailUrl);
  await expect(page.getByRole("heading", { name: "活動が見つかりません" })).toBeVisible();
});

test("a failed deletion shows the error and keeps the activity open", async ({ page }) => {
  const { deletions } = await mockActivity(page, {
    me: (route) => route.fulfill({ json: identity }),
    remove: async () => 403,
  });
  await page.goto(detailUrl);
  await page.getByRole("button", { name: "削除" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "削除する" }).click();
  await expect(dialog.getByRole("alert")).toHaveText("この操作を行う権限がありません。");
  await expect(dialog.getByRole("button", { name: "削除する" })).toBeEnabled();
  await expect(page).toHaveURL(detailUrl);
  expect(deletions).toHaveLength(1);
});

for (const [label, me] of [
  ["signed-out visitors", (route) => route.fulfill({ status: 302, headers: { location: "/access-prompt" } })],
  ["members without scheduling permission", (route) => route.fulfill({ status: 403 })],
  ["invalid permission data", (route) => route.fulfill({ json: { permissions: { access_scheduling: "true" } } })],
]) {
  test(`${label} do not see the delete button`, async ({ page }) => {
    const { deletions } = await mockActivity(page, { me });
    const meRequest = page.waitForRequest("**/api/me");
    await page.goto(detailUrl);
    await expect(page.getByRole("heading", { name: "活動詳細" })).toBeVisible();
    await meRequest;
    await expect(page.getByRole("button", { name: "削除" })).toHaveCount(0);
    expect(deletions).toEqual([]);
  });
}
