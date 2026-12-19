import { expect, test } from "@playwright/test";

const month = "2027-01";
const cycleId = "sch_202701";
const answerDeadline = "2026-12-19T14:59:59Z";
const decisionDeadline = "2026-12-20T14:59:59Z";
const submittedAt = "2026-12-01T00:00:00Z";
const candidates = [
  { id: "cand_08", starts_at: "2027-01-08T08:00:00Z", ends_at: "2027-01-08T11:00:00Z" },
  { id: "cand_12", starts_at: "2027-01-12T09:00:00Z", ends_at: "2027-01-12T11:00:00Z" },
];

test.use({ serviceWorkers: "block", timezoneId: "America/Los_Angeles" });

function cycleFixture(overrides = {}) {
  return {
    id: cycleId,
    kind: "activity",
    title: "2027年1月の対面活動",
    status: "collecting",
    target_month: month,
    answer_deadline_at: answerDeadline,
    decision_deadline_at: decisionDeadline,
    candidates,
    my_response: null,
    progress: { submitted: 1, total: 3 },
    result: null,
    ...overrides,
  };
}

async function mockOrganizer(page, accessScheduling = true) {
  await page.route("**/api/me", (route) => route.fulfill({
    json: {
      email: "organizer@example.com",
      permissions: { access_scheduling: accessScheduling },
    },
  }));
}

for (const [device, viewport] of [
  ["desktop", { width: 1280, height: 900 }],
  ["mobile", { width: 390, height: 844 }],
]) {
  test(`organizer opens a scheduling cycle and saves availability on ${device}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    // November in the browser time zone and December in Japan.
    await page.clock.setFixedTime(new Date(submittedAt));
    await mockOrganizer(page);

    let cycle;
    const startRequests = [];
    const savedResponses = [];
    await page.route(/\/api\/scheduling(?:[/?]|$)/, async (route) => {
      const request = route.request();
      const { pathname, searchParams } = new URL(request.url());
      if (pathname === "/api/scheduling" && request.method() === "POST") {
        startRequests.push({ key: request.headers()["idempotency-key"], body: request.postDataJSON() });
        if (startRequests.length === 1) {
          return route.fulfill({ status: 503, json: { error: { code: "unavailable" } } });
        }
        cycle = cycleFixture();
        return route.fulfill({ status: 201, json: { cycle } });
      }
      if (pathname === "/api/scheduling") {
        const selectedMonth = searchParams.get("month");
        const cycles = cycle && selectedMonth === month
          ? [{ id: cycle.id, kind: cycle.kind, title: cycle.title, status: cycle.status }]
          : [];
        return route.fulfill({ json: { month: selectedMonth, cycles } });
      }
      if (pathname === "/api/scheduling/setup" && searchParams.get("kind") === "activity") {
        const targetMonth = searchParams.get("target_month");
        const february = targetMonth === "2027-02";
        return route.fulfill({
          json: {
            kind: "activity",
            target_month: targetMonth,
            time_zone: "Asia/Tokyo",
            answer_deadline_at: february ? "2027-01-19T14:59:59Z" : answerDeadline,
            decision_deadline_at: february ? "2027-01-20T14:59:59Z" : decisionDeadline,
            existing_cycle_id: null,
          },
        });
      }
      if (pathname === `/api/scheduling/${cycleId}` && cycle) {
        return route.fulfill({ json: { cycle } });
      }
      if (pathname === `/api/scheduling/${cycleId}/my-response` && cycle && request.method() === "PUT") {
        const body = request.postDataJSON();
        savedResponses.push(body);
        if (!cycle.my_response) cycle.progress = { submitted: 2, total: 3 };
        cycle.my_response = { submitted_at: submittedAt, ...body };
        return route.fulfill({ json: { my_response: cycle.my_response, progress: cycle.progress } });
      }
      return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
    });

    await page.goto("/adjust");
    const selectedMonth = page.getByRole("combobox", { name: "対象月" });
    await expect(selectedMonth).toHaveValue(month);
    const schedule = page.getByRole("region", { name: "受付スケジュール" });
    await expect(schedule).toContainText(/12月19日.*23:59/);
    await expect(schedule).not.toContainText(/12月20日.*23:59/);
    await expect(schedule).not.toContainText("自動調整期限");

    await selectedMonth.selectOption("2027-02");
    await expect(page).toHaveURL(/month=2027-02$/);
    await expect(page.getByRole("table", { name: "2027年2月の候補日カレンダー" })).toBeVisible();
    await selectedMonth.selectOption(month);
    await expect(page.getByRole("table", { name: "2027年1月の候補日カレンダー" })).toBeVisible();

    const review = page.getByRole("button", { name: "確認へ進む" });
    await expect(review).toBeDisabled();
    await page.getByRole("button", { name: /1月8日/ }).click();
    await expect(review).toBeEnabled();
    const firstDate = page.getByRole("group", { name: /1月8日/ });
    await expect(firstDate.getByLabel("開始")).toHaveValue("17:00");
    await expect(firstDate.getByLabel("終了")).toHaveValue("20:00"); 
    await firstDate.getByLabel("開始").fill("17:00");
    await firstDate.getByLabel("終了").fill("16:00");
    await expect(review).toBeDisabled();
    await expect(page.getByRole("alert")).toContainText("終了時刻は開始時刻より後");
    await firstDate.getByLabel("終了").fill("20:00");

    await page.getByRole("button", { name: /1月12日/ }).click();
    const secondDate = page.getByRole("group", { name: /1月12日/ });
    await secondDate.getByLabel("開始").fill("18:00");
    await secondDate.getByLabel("終了").fill("20:00");
    await review.click();
    const reviewPanel = page.getByRole("region", { name: "回答受付を開始しますか？" });
    await expect(reviewPanel).toContainText("2027年1月");
    await expect(reviewPanel).toContainText(/12月19日.*23:59/);
    await expect(reviewPanel.getByRole("list", { name: "候補日時" })).toContainText("17:00〜20:00");
    await reviewPanel.getByRole("button", { name: "入力に戻る" }).click();
    await expect(firstDate.getByLabel("開始")).toHaveValue("17:00");
    await expect(secondDate.getByLabel("終了")).toHaveValue("20:00");

    await review.click();
    const start = reviewPanel.getByRole("button", { name: "回答受付を開始", exact: true });
    await start.click();
    await expect(reviewPanel.getByRole("alert")).toContainText("回答受付を開始できませんでした");
    await start.click();
    await expect(page.getByText("回答受付中", { exact: true })).toBeVisible();
    expect(startRequests).toHaveLength(2);
    expect(startRequests[0].key).toBeTruthy();
    expect(startRequests[0].body).toEqual({
      kind: "activity",
      target_month: month,
      candidates: [
        { starts_at: "2027-01-08T17:00:00+09:00", ends_at: "2027-01-08T20:00:00+09:00" },
        { starts_at: "2027-01-12T18:00:00+09:00", ends_at: "2027-01-12T20:00:00+09:00" },
      ],
    });
    expect(startRequests[1]).toEqual(startRequests[0]);

    const save = page.getByRole("button", { name: "回答を保存" });
    await expect(save).toBeDisabled();
    await page.getByRole("button", { name: "未回答を参加不可にする" }).click();
    await save.click();
    await expect(page.getByText("回答を保存しました。")).toBeVisible();
    expect(savedResponses).toEqual([{ available_candidate_ids: [] }]);

    await page.reload();
    const firstAnswer = page.getByRole("group", { name: /1月8日/ });
    const secondAnswer = page.getByRole("group", { name: /1月12日/ });
    await expect(firstAnswer.getByRole("radio", { name: "参加不可" })).toBeChecked();
    await expect(secondAnswer.getByRole("radio", { name: "参加不可" })).toBeChecked();
    await expect(page.getByText(/3人中\s*2人が回答済み/)).toBeVisible();

    await firstAnswer.getByText("参加可", { exact: true }).click();
    await save.click();
    await expect(page.getByText("回答を保存しました。")).toBeVisible();
    expect(savedResponses[1]).toEqual({ available_candidate_ids: ["cand_08"] });
    expect(await page.locator("body").evaluate((body) => body.scrollWidth))
      .toBeLessThanOrEqual(viewport.width);
  });
}

test("a direct cycle link displays aggregation status and forwards the confirmed month to registration", async ({ page }) => {
  await page.route("**/api/me", (route) => route.fulfill({ status: 401 }), { times: 1 });
  let cycle = cycleFixture({ status: "processing" });
  await page.route(`**/api/scheduling/${cycleId}`, (route) => route.fulfill({ json: { cycle } }));
  await page.goto(`/adjust?cycle=${cycleId}`);
  const login = page.getByRole("link", { name: /Cloudflare Access/ });
  await expect(login).toHaveAttribute("href", `/adjust?cycle=${cycleId}`);
  await mockOrganizer(page);
  await login.click();
  await expect(page).toHaveURL(`/adjust?cycle=${cycleId}`);
  await expect(page.getByRole("combobox", { name: "対象月" })).toHaveValue(month);
  const registration = page.getByRole("link", { name: "教室を登録" });
  await expect(page.getByText("集計中", { exact: true })).toBeVisible();
  await expect(registration).toHaveCount(0);

  cycle = cycleFixture({ status: "aggregated", result: { eligible_candidate_ids: ["cand_12"] } });
  await page.reload();
  await expect(page.getByText("日程確定", { exact: true })).toBeVisible();
  await expect(page.getByText(/1月12日.*18:00〜20:00/)).toBeVisible();
  await expect(page.getByText(/1月8日.*17:00〜20:00/)).toHaveCount(0);
  await expect(registration).toHaveAttribute("href", `/register?tab=activity&month=${month}`);
  await registration.click();
  await expect(page).toHaveURL(/\/register\?tab=activity&month=2027-01$/);

  cycle = cycleFixture({ status: "no_match", result: { reason: "no_eligible_candidate" } });
  await page.goto(`/adjust?cycle=${cycleId}`);
  await expect(page.getByText("日程未確定", { exact: true })).toBeVisible();
  await expect(registration).toHaveCount(0);
});

test("the organizer gate preserves direct links and blocks users without scheduling permission", async ({ page }) => {
  const directPath = `/adjust?cycle=${cycleId}`;
  let authenticated = false;
  await page.route("**/api/me", (route) => authenticated
    ? route.fulfill({ json: { email: "organizer@example.com", permissions: { access_scheduling: false } } })
    : route.fulfill({ status: 401, json: { error: { code: "unauthorized" } } }));
  await page.goto(directPath);
  await expect(page.getByRole("link", { name: /ログイン/ })).toHaveAttribute("href", directPath);
  await expect(page.getByRole("combobox", { name: "対象月" })).toHaveCount(0);

  authenticated = true;
  await page.getByRole("link", { name: /ログイン/ }).click();
  await expect(page.getByText(/権限がありません/)).toBeVisible();
  await expect(page.getByRole("combobox", { name: "対象月" })).toHaveCount(0);
});
