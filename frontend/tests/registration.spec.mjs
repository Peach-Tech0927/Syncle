import { expect, test } from "@playwright/test";

const candidateMonth = "2027-01";
const candidate = {
  cycle_id: "cycle_202701",
  candidate_id: "candidate_22",
  title: "対面活動",
  starts_at: "2027-01-22T17:00:00+09:00",
  ends_at: "2027-01-22T20:00:00+09:00",
  available_count: 5,
  registration_status: "unregistered",
  activity_id: null,
};

async function fixtureRegistrationApi(page) {
  // Cloudflare Access はローカル Worker では通過できないため、
  // この画面テストでは認証・掲載・読み込みに同じテストデータを使う。
  const activities = new Map();
  const requests = [];
  await page.route("**/api/me", (route) => route.fulfill({
    json: { email: "organizer@example.com", permissions: { access_scheduling: true } },
  }));
  await page.route("**/api/organizer/activity-candidates?*", (route) => {
    const month = new URL(route.request().url()).searchParams.get("month");
    const published = activities.has("act_classroom");
    return route.fulfill({
      json: {
        month,
        items: month === candidateMonth ? [{
          ...candidate,
          registration_status: published ? "registered" : "unregistered",
          activity_id: published ? "act_classroom" : null,
        }] : [],
      },
    });
  });
  await page.route("**/api/organizer/activities", (route) => {
    const request = route.request();
    const input = request.postDataJSON();
    requests.push({ body: input, idempotencyKey: request.headers()["idempotency-key"] });
    const id = input.kind === "activity" ? "act_classroom" : "evt_exchange";
    const detail = {
      id,
      title: input.title,
      kind: input.kind,
      status: "confirmed",
      location: input.location,
      occurrences: input.occurrences ?? [{
        date: "2027-01-22",
        starts_at: candidate.starts_at,
        ends_at: candidate.ends_at,
      }],
      description: input.description,
      participant_note: input.participant_note,
      official_event_url: null,
      google_calendar: input.register_google_calendar ? { status: "pending", event_url: null } : null,
    };
    activities.set(id, detail);
    return route.fulfill({ status: 201, json: detail });
  });
  await page.route("**/api/activities?*", (route) => {
    const month = new URL(route.request().url()).searchParams.get("month");
    const items = [...activities.values()].flatMap((activity) => {
      const occurrences = activity.occurrences.filter(({ date }) => date.startsWith(month + "-"));
      return occurrences.length ? [{
        id: activity.id,
        title: activity.title,
        kind: activity.kind,
        status: activity.status,
        location: activity.location,
        occurrences,
      }] : [];
    });
    return route.fulfill({ json: { month, time_zone: "Asia/Tokyo", items, notes: [] } });
  });
  await page.route("**/api/activities/*", (route) => {
    const id = new URL(route.request().url()).pathname.split("/").at(-1);
    const detail = activities.get(id);
    return detail ? route.fulfill({ json: detail }) : route.fulfill({ status: 404 });
  });
  return requests;
}

async function expectNoOverflow(page) {
  await expect.poll(() => page.evaluate(() =>
    document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )).toBeLessThanOrEqual(0);
}

async function checkCalendarOption(page) {
  const check = page.getByRole("checkbox", { name: "Googleカレンダーに登録する" });
  const button = page.getByRole("button", { name: "登録内容を確認" });
  await expect(check).toBeChecked();
  const control = await check.boundingBox();
  const submit = await button.boundingBox();
  expect(control.x).toBeGreaterThan(submit.x + submit.width);
  expect(Math.abs(control.y + control.height / 2 - submit.y - submit.height / 2)).toBeLessThan(3);
  return check;
}

for (const [device, viewport] of [
  ["desktop", { width: 1280, height: 900 }],
  ["smartphone", { width: 390, height: 844 }],
]) {
  test.describe(device, () => {
    test.use({ viewport, timezoneId: "America/New_York" });

    test("publishes a confirmed classroom activity to the month calendar", async ({ page }) => {
      const requests = await fixtureRegistrationApi(page);
      await page.goto("/register?month=2027-01");
      await expect(page.getByRole("heading", { name: "確定した日程" })).toBeVisible();
      await expect(page.getByRole("group", { name: "対面活動の対象月" })).toContainText("2027年1月");
      await page.getByRole("checkbox", { name: /2027年1月22日.*17:00〜20:00/ }).check();
      await page.getByLabel("号館").fill("9");
      await page.getByLabel("号室").fill("405");
      await page.getByLabel("活動内容").fill("今月の制作進捗を共有する");
      await page.getByRole("tabpanel", { name: "対面活動" }).getByLabel("当日の案内").fill("入口で集合");
      await checkCalendarOption(page);
      await expectNoOverflow(page);

      await page.getByRole("button", { name: "登録内容を確認" }).click();
      await expect(page.getByRole("heading", { name: "登録内容を確認" })).toBeVisible();
      await expect(page.getByText("9号館405号室")).toBeVisible();
      expect(requests).toHaveLength(0);
      await page.getByRole("button", { name: "登録する", exact: true }).click();
      await expect(page.getByRole("heading", { name: "登録結果" })).toBeVisible();
      await expect(page.getByRole("cell", { name: "登録済み" })).toBeVisible();
      expect(requests).toEqual([{
        body: {
          kind: "activity",
          register_google_calendar: true,
          title: "対面活動",
          cycle_id: candidate.cycle_id,
          candidate_id: candidate.candidate_id,
          location: { venue: "9", room: "405" },
          description: "今月の制作進捗を共有する",
          participant_note: "入口で集合",
        },
        idempotencyKey: expect.stringMatching(/\S/),
      }]);

      await page.getByRole("link", { name: "活動一覧を開く" }).click();
      await expect(page).toHaveURL(/\/check\?month=2027-01$/);
      await expect(page.getByRole("heading", { name: "2027年1月" })).toBeVisible();
      await expect(page.getByRole("link", { name: /9号館405号室/ })).toContainText("17:00〜20:00");
      await expectNoOverflow(page);
    });

    test("publishes a multi-day event to the weekend list of its month", async ({ page }) => {
      const requests = await fixtureRegistrationApi(page);
      await page.goto("/register");
      await page.getByRole("tab", { name: "イベント" }).click();
      await page.getByLabel("イベント名").fill("冬の交流会");
      await page.getByLabel("開始日").fill("2027-01-30");
      await page.getByLabel("終了日").fill("2027-02-01");
      await page.getByLabel("場所（会場）").fill("学生会館");
      await checkCalendarOption(page);
      await expectNoOverflow(page);

      await page.getByRole("button", { name: "登録内容を確認" }).click();
      await expect(page.getByRole("heading", { name: "登録内容を確認" })).toBeVisible();
      await expect(page.getByText("冬の交流会", { exact: true })).toBeVisible();
      expect(requests).toHaveLength(0);
      await page.getByRole("button", { name: "イベントを登録", exact: true }).click();
      await expect(page.getByRole("heading", { name: "イベントを登録しました" })).toBeVisible();
      expect(requests).toEqual([{
        body: {
          kind: "event",
          register_google_calendar: true,
          title: "冬の交流会",
          location: { type: "external_venue", venue: "学生会館" },
          description: null,
          participant_note: null,
          occurrences: ["2027-01-30", "2027-01-31", "2027-02-01"].map((date) => ({
            date, starts_at: null, ends_at: null,
          })),
        },
        idempotencyKey: expect.stringMatching(/\S/),
      }]);

      await page.getByRole("link", { name: "活動一覧で確認" }).click();
      await expect(page).toHaveURL(/\/check\?month=2027-01$/);
      const event = page.getByRole("region", { name: "土日のイベント" }).getByRole("link", { name: /冬の交流会/ });
      await expect(event).toContainText("2027年1月30日");
      await expect(event).toContainText("2027年2月1日");
      await expectNoOverflow(page);
    });

    for (const kind of ["activity", "event"]) {
      test(`can opt out, review, and publish ${kind} without Google Calendar`, async ({ page }) => {
        const requests = await fixtureRegistrationApi(page);
        await page.goto("/register?month=2027-01&tab=" + kind);
        if (kind === "activity") {
          await page.getByRole("checkbox", { name: /2027年1月22日/ }).check();
          await page.getByLabel("号館").fill("9");
          await page.getByLabel("号室").fill("405");
        } else {
          await page.getByLabel("イベント名").fill("交流会");
          await page.getByLabel("開始日").fill("2027-01-30");
        }
        const checkbox = await checkCalendarOption(page);
        await checkbox.uncheck();
        const review = page.getByRole("button", { name: "登録内容を確認" });
        await review.click();
        await expect(page.getByText(/登録しない/)).toBeVisible();
        await page.getByRole("button", { name: "入力に戻る" }).click();
        await expect(checkbox).not.toBeChecked();
        await review.click();
        await page.getByRole("button", { name: kind === "activity" ? "登録する" : "イベントを登録", exact: true }).click();
        await expect.poll(() => requests.length).toBe(1);
        expect(requests[0].body.register_google_calendar).toBe(false);
        if (kind === "event") {
          await page.getByRole("button", { name: "別のイベントを登録" }).click();
          await expect(checkbox).toBeChecked();
        }
      });
    }
  });
}
