import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { expect, test as base } from "@playwright/test";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";

const run = promisify(execFile);
const backend = fileURLToPath(new URL("../../backend/", import.meta.url));
const openApiMethods = new Set(["get", "put", "post", "delete", "options", "head", "patch", "trace"]);

const test = base.extend({
  plannedOperations: [async ({}, use) => {
    const { stdout } = await run("uv", ["run", "--locked", "python", "scripts/list_unimplemented_api.py"], {
      cwd: backend,
    });
    await use(JSON.parse(stdout));
  }, { scope: "worker" }],
});

function operationLabel(method, path) {
  return `${method.toUpperCase()} ${path}`;
}

for (const path of ["/health", "/health/db"]) {
  test(`GET ${path} returns the health response`, async ({ request }) => {
    const response = await request.get(path);
    expect(response.status()).toBe(200);
    expect(response.headers()["content-type"]).toContain("application/json");
    expect(await response.json()).toEqual({ status: "ok" });
  });
}

for (const path of ["/check", "/health/db"]) {
  test(`deployment check accepts the local Worker at ${path}`, async ({ baseURL }) => {
    await run("uv", ["run", "--locked", "python", "scripts/check_deployment.py", baseURL, path], {
      cwd: backend,
    });
  });
}

test("Worker rejects unsupported methods and unknown API paths", async ({ request }) => {
  const unsupported = await request.post("/health");
  expect(unsupported.status()).toBe(405);
  expect(unsupported.headers().allow).toBe("GET");

  const unknown = await request.get("/api/ci-unknown", {
    headers: { accept: "text/html", "sec-fetch-mode": "navigate" },
  });
  expect(unknown.status()).toBe(404);
  expect(await unknown.json()).toEqual({ detail: "Not Found" });
});

test("GET /api/activities returns activities and notes saved in D1", async ({ request }) => {
  const response = await request.get("/api/activities", { params: { month: "2027-02" } });
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({
    month: "2027-02",
    time_zone: "Asia/Tokyo",
    items: [
      {
        id: "act_no_room", kind: "activity", title: "教室未定の対面活動", status: "completed",
        location: null,
        occurrences: [{
          date: "2027-02-01", starts_at: "2027-02-01T00:30:00+09:00", ends_at: "2027-02-01T02:00:00+09:00",
        }],
      },
      {
        id: "act_classroom", kind: "activity", title: "対面活動", status: "confirmed",
        location: { venue: "9", room: "405" },
        occurrences: [{
          date: "2027-02-20", starts_at: "2027-02-20T17:00:00+09:00", ends_at: "2027-02-20T20:00:00+09:00",
        }],
      },
      {
        id: "evt_multi_day", kind: "event", title: "地域交流フェスティバル", status: "confirmed",
        location: { type: "external_venue", venue: "市民交流センター" },
        occurrences: [{
          date: "2027-02-28", starts_at: "2027-02-28T14:00:00+09:00", ends_at: "2027-02-28T16:00:00+09:00",
        }],
      },
    ],
    notes: [{ date: "2027-02-08", label: "活動準備日" }],
  });

  // 時刻が未定の開催日は、D1 の NULL を null で返す。
  const undecided = await request.get("/api/activities", { params: { month: "2027-03" } });
  expect((await undecided.json()).items[0].occurrences)
    .toEqual([{ date: "2027-03-01", starts_at: null, ends_at: null }]);
});

test("GET /api/activities returns school events as notes with a category", async ({ request }) => {
  const response = await request.get("/api/activities", { params: { month: "2027-04" } });
  expect(response.status()).toBe(200);
  expect((await response.json()).notes).toEqual([
    { date: "2027-04-29", label: "祝日授業日", category: "school", description: "昭和の日" },
  ]);
});

test("GET /api/activities returns empty lists for a month without data", async ({ request }) => {
  const month = "2027-01";
  const response = await request.get("/api/activities", { params: { month } });
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({ month, time_zone: "Asia/Tokyo", items: [], notes: [] });
});

test("GET /api/activities rejects a missing or invalid month", async ({ request }) => {
  const invalid = [undefined, "2027-00", "2027-13", "2027-1", "0000-01", "２０２６-12"];
  for (const month of invalid) {
    const response = await request.get("/api/activities", { params: month ? { month } : {} });
    expect(response.status(), month).toBe(422);
    expect(await response.json(), month).toEqual({
      error: { code: "validation_error", message: "入力内容を確認してください。" },
    });
  }
});

test("GET /api/me rejects requests without a verified Cloudflare Access assertion", async ({ request }) => {
  // Access を経由しないローカル Worker では、Cookie やメールのヘッダーだけでは本人と認めない。
  for (const headers of [{}, {
    cookie: "CF_Authorization=unverified",
    "cf-access-authenticated-user-email": "organizer@example.com",
    "cf-access-jwt-assertion": "invalid",
  }]) {
    const response = await request.get("/api/me", { headers });
    expect(response.status()).toBe(401);
    expect(response.headers()["cache-control"]).toBe("private, no-store");
    expect(await response.json()).toEqual({
      error: { code: "unauthenticated", message: "運営ページでログインしてください。" },
    });
  }

  const document = await (await request.get("/openapi.json")).json();
  const operation = document.paths["/api/me"].get;
  expect(operation["x-implementation-status"]).toBeUndefined();
  expect(operation.security).toEqual([{ CloudflareAccess: [] }]);
  expect(Object.keys(operation.responses).sort()).toEqual(["200", "401", "403"]);
});

test("scheduling routes require Cloudflare Access and document valid examples", async ({ request }) => {
  const document = await (await request.get("/openapi.json")).json();
  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);

  for (const [method, path, statuses, url] of [
    ["get", "/api/scheduling", ["200", "401", "403", "422"], "/api/scheduling?month=2027-01"],
    ["get", "/api/scheduling/setup", ["200", "401", "403", "422"],
      "/api/scheduling/setup?kind=activity&target_month=2027-01"],
    ["post", "/api/scheduling", ["201", "401", "403", "409", "422"], "/api/scheduling"],
  ]) {
    const label = operationLabel(method, path);
    const operation = document.paths[path][method];
    expect(operation["x-implementation-status"], label).toBeUndefined();
    expect(operation.security, label).toEqual([{ CloudflareAccess: [] }]);
    expect(Object.keys(operation.responses).sort(), label).toEqual(statuses);

    const payloads = Object.entries(operation.responses);
    if (operation.requestBody) {
      payloads.push(["request", operation.requestBody]);
    }
    for (const [kind, payload] of payloads) {
      const content = payload.content["application/json"];
      const validate = ajv.compile({ ...content.schema, components: document.components });
      const examples = "example" in content
        ? [content.example]
        : Object.values(content.examples ?? {}).map(({ value }) => value);
      expect(examples.length, `${label} ${kind}`).toBeGreaterThan(0);
      for (const example of examples) {
        expect(validate(example), `${label} ${kind}: ${ajv.errorsText(validate.errors)}`).toBe(true);
      }
    }

    // Access を経由しないローカル Worker では、D1 を読み書きする前に 401 を返す。
    const data = operation.requestBody?.content["application/json"].examples.activity.value;
    const response = await request.fetch(url, { method, data });
    expect(response.status(), label).toBe(401);
    expect(await response.json(), label).toEqual({
      error: { code: "unauthenticated", message: "運営ページでログインしてください。" },
    });
  }
});

test("POST /api/organizer/activities requires Cloudflare Access and documents valid examples", async ({ request }) => {
  const document = await (await request.get("/openapi.json")).json();
  const operation = document.paths["/api/organizer/activities"].post;
  expect(operation["x-implementation-status"]).toBeUndefined();
  expect(operation.security).toEqual([{ CloudflareAccess: [] }]);
  expect(Object.keys(operation.responses).sort()).toEqual(["201", "401", "403", "404", "409", "422"]);
  expect(operation.parameters).toContainEqual(expect.objectContaining({ name: "Idempotency-Key", in: "header" }));

  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);
  const payloads = [["request", operation.requestBody], ...Object.entries(operation.responses)];
  for (const [kind, payload] of payloads) {
    const content = payload.content["application/json"];
    const validate = ajv.compile({ ...content.schema, components: document.components });
    const examples = "example" in content
      ? [content.example]
      : Object.values(content.examples ?? {}).map(({ value }) => value);
    expect(examples.length, kind).toBeGreaterThan(0);
    for (const example of examples) {
      expect(validate(example), `${kind}: ${ajv.errorsText(validate.errors)}`).toBe(true);
    }
  }

  // Access を経由しないローカル Worker では、掲載する前に 401 を返す。
  const data = operation.requestBody.content["application/json"].examples.activity.value;
  const response = await request.post("/api/organizer/activities", { data });
  expect(response.status()).toBe(401);
  expect(await response.json()).toEqual({
    error: { code: "unauthenticated", message: "運営ページでログインしてください。" },
  });
});

test("DELETE /api/organizer/activities/{activity_id} requires Cloudflare Access and keeps the activity", async ({ request }) => {
  const document = await (await request.get("/openapi.json")).json();
  const operation = document.paths["/api/organizer/activities/{activity_id}"].delete;
  expect(operation["x-implementation-status"]).toBeUndefined();
  expect(operation.operationId).toBe("delete_activity");
  expect(operation.security).toEqual([{ CloudflareAccess: [] }]);
  expect(Object.keys(operation.responses).sort()).toEqual(["204", "401", "403", "404"]);
  expect(operation.responses["204"].content).toBeUndefined();
  expect(operation.parameters).toContainEqual(expect.objectContaining({ name: "activity_id", in: "path", required: true }));

  // Access を経由しないローカル Worker では、削除する前に 401 を返す。
  const response = await request.delete("/api/organizer/activities/act_no_room");
  expect(response.status()).toBe(401);
  expect(await response.json()).toEqual({
    error: { code: "unauthenticated", message: "運営ページでログインしてください。" },
  });
  expect((await request.get("/api/activities/act_no_room")).status()).toBe(200);
});

test("PUT /api/scheduling/{cycle_id}/my-response requires Cloudflare Access and documents valid examples", async ({ request }) => {
  const document = await (await request.get("/openapi.json")).json();
  const operation = document.paths["/api/scheduling/{cycle_id}/my-response"].put;
  expect(operation["x-implementation-status"]).toBeUndefined();
  expect(operation.security).toEqual([{ CloudflareAccess: [] }]);
  expect(Object.keys(operation.responses).sort()).toEqual(["200", "401", "403", "404", "409", "422"]);
  expect(operation.parameters).toContainEqual(expect.objectContaining({ name: "cycle_id", in: "path", required: true }));

  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);
  const payloads = [["request", operation.requestBody], ...Object.entries(operation.responses)];
  for (const [kind, payload] of payloads) {
    const content = payload.content["application/json"];
    const validate = ajv.compile({ ...content.schema, components: document.components });
    const examples = "example" in content
      ? [content.example]
      : Object.values(content.examples ?? {}).map(({ value }) => value);
    expect(examples.length, kind).toBeGreaterThan(0);
    for (const example of examples) {
      expect(validate(example), `${kind}: ${ajv.errorsText(validate.errors)}`).toBe(true);
    }
  }

  // Access を経由しないローカル Worker では、回答を保存する前に 401 を返す。
  const data = operation.requestBody.content["application/json"].examples.available_dates.value;
  const response = await request.put("/api/scheduling/sch_202701/my-response", { data });
  expect(response.status()).toBe(401);
  expect(await response.json()).toEqual({
    error: { code: "unauthenticated", message: "運営ページでログインしてください。" },
  });
});

test("GET /api/organizer/activity-candidates requires Cloudflare Access and documents valid examples", async ({ request }) => {
  const document = await (await request.get("/openapi.json")).json();
  const operation = document.paths["/api/organizer/activity-candidates"].get;
  expect(operation["x-implementation-status"]).toBeUndefined();
  expect(operation.operationId).toBe("list_activity_registration_candidates");
  expect(operation.security).toEqual([{ CloudflareAccess: [] }]);
  expect(Object.keys(operation.responses).sort()).toEqual(["200", "401", "403", "422"]);
  expect(operation.parameters).toContainEqual(expect.objectContaining({ name: "month", in: "query", required: true }));

  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);
  for (const [status, { content }] of Object.entries(operation.responses)) {
    const { schema, example } = content["application/json"];
    const validate = ajv.compile({ ...schema, components: document.components });
    expect(validate(example), `${status}: ${ajv.errorsText(validate.errors)}`).toBe(true);
  }

  // Access を経由しないローカル Worker では、月の検証より前に 401 を返す。
  for (const url of ["/api/organizer/activity-candidates?month=2027-01", "/api/organizer/activity-candidates"]) {
    const response = await request.get(url);
    expect(response.status(), url).toBe(401);
    expect(await response.json(), url).toEqual({
      error: { code: "unauthenticated", message: "運営ページでログインしてください。" },
    });
  }
});

test("GET /api/scheduling/{cycle_id} requires Cloudflare Access and documents valid examples", async ({ request }) => {
  const document = await (await request.get("/openapi.json")).json();
  const operation = document.paths["/api/scheduling/{cycle_id}"].get;
  expect(operation["x-implementation-status"]).toBeUndefined();
  expect(operation.security).toEqual([{ CloudflareAccess: [] }]);
  expect(Object.keys(operation.responses).sort()).toEqual(["200", "401", "403", "404"]);
  expect(operation.parameters).toContainEqual(expect.objectContaining({ name: "cycle_id", in: "path", required: true }));
  // 固定のパスは調整回IDとして扱わず、回答受付の準備として残す。
  expect(document.paths["/api/scheduling/setup"].get.operationId).toBe("get_scheduling_setup");

  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);
  const examples = operation.responses["200"].content["application/json"].examples;
  expect(Object.keys(examples).sort()).toEqual(["aggregated", "collecting", "no_match"]);
  for (const [status, payload] of Object.entries(operation.responses)) {
    const content = payload.content["application/json"];
    const validate = ajv.compile({ ...content.schema, components: document.components });
    const values = "example" in content ? [content.example] : Object.values(content.examples).map(({ value }) => value);
    for (const value of values) {
      expect(validate(value), `${status}: ${ajv.errorsText(validate.errors)}`).toBe(true);
    }
  }

  // Access を経由しないローカル Worker では、D1 を参照する前に 401 を返す。
  const response = await request.get("/api/scheduling/sch_202701");
  expect(response.status()).toBe(401);
  expect(await response.json()).toEqual({
    error: { code: "unauthenticated", message: "運営ページでログインしてください。" },
  });
});

test("GET /api/activities/{activity_id} returns the detail saved in D1", async ({ request }) => {
  const response = await request.get("/api/activities/evt_multi_day");
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({
    id: "evt_multi_day", kind: "event", title: "地域交流フェスティバル", status: "confirmed",
    location: { type: "external_venue", venue: "市民交流センター" },
    occurrences: [
      { date: "2027-02-28", starts_at: "2027-02-28T14:00:00+09:00", ends_at: "2027-02-28T16:00:00+09:00" },
      { date: "2027-03-01", starts_at: null, ends_at: null },
    ],
    description: "地域の団体と交流するイベントに参加します。",
    participant_note: "会場の正面入口に集合してください。",
    official_event_url: "https://example.com/events/exchange-festival",
    google_calendar: {
      status: "registered", event_url: "https://calendar.google.com/calendar/event?eid=day1",
    },
  });

  const classroom = await (await request.get("/api/activities/act_classroom")).json();
  expect(classroom.location).toEqual({ venue: "9", room: "405" });
  expect(classroom.google_calendar).toEqual({ status: "pending", event_url: null });
  const excluded = await (await request.get("/api/activities/act_no_room")).json();
  expect(excluded.google_calendar).toBeNull();
});

test("GET /api/activities/{activity_id} returns 404 for an unknown activity", async ({ request }) => {
  const response = await request.get("/api/activities/missing");
  expect(response.status()).toBe(404);
  expect(await response.json()).toEqual({
    error: { code: "not_found", message: "指定されたデータが見つかりません。" },
  });
});

test("OpenAPI documents implemented routes and validates planned examples", async ({ request, plannedOperations }) => {
  const response = await request.get("/openapi.json");
  expect(response.status()).toBe(200);
  const document = await response.json();
  expect(document.openapi).toMatch(/^3\.1\./);
  expect(document.paths["/health"].get.responses["200"]).toBeDefined();
  expect(document.paths["/health/db"].get.responses["200"]).toBeDefined();

  const activityList = document.paths["/api/activities"].get;
  const month = activityList.parameters.find(({ name }) => name === "month");
  expect(month).toMatchObject({ in: "query", required: true, schema: { type: "string" } });
  const validateMonth = new Ajv2020().compile(month.schema);
  for (const [value, valid] of [
    ["2027-01", true], ["9999-12", true], ["0000-01", false], ["2027-13", false], ["２０２６-12", false],
  ]) {
    expect(validateMonth(value), value).toBe(valid);
  }

  expect(document.components.securitySchemes.CloudflareAccess).toMatchObject({
    type: "apiKey",
    in: "cookie",
    name: "CF_Authorization",
  });

  const documentedPlans = [];
  for (const [path, pathItem] of Object.entries(document.paths)) {
    for (const [method, operation] of Object.entries(pathItem)) {
      if (openApiMethods.has(method) && operation?.["x-implementation-status"] === "planned") {
        documentedPlans.push(operationLabel(method, path));
      }
    }
  }
  const expectedPlans = plannedOperations.map(({ method, path }) => operationLabel(method, path));
  expect(documentedPlans.sort()).toEqual(expectedPlans.sort());

  const ajv = new Ajv2020({ strict: false, allErrors: true });
  addFormats(ajv);
  const activityDetail = document.paths["/api/activities/{activity_id}"].get;
  expect(Object.keys(activityDetail.responses).sort()).toEqual(["200", "404"]);

  // 実装済みの操作は、実際の応答が公開しているスキーマに一致することを確認する。
  for (const [operation, status, url] of [
    [activityList, 200, "/api/activities?month=2027-02"],
    [activityList, 422, "/api/activities?month=2027-13"],
    [activityList, 422, "/api/activities"],
    [activityDetail, 200, "/api/activities/evt_multi_day"],
    [activityDetail, 200, "/api/activities/act_no_room"],
    [activityDetail, 404, "/api/activities/missing"],
  ]) {
    const actual = await request.get(url);
    expect(actual.status(), url).toBe(status);
    const { schema, example } = operation.responses[status].content["application/json"];
    const validate = ajv.compile({ ...schema, components: document.components });
    for (const payload of [await actual.json(), example]) {
      expect(validate(payload), `${status} ${url}: ${ajv.errorsText(validate.errors)}`).toBe(true);
    }
  }

  for (const { method, path, spec } of plannedOperations) {
    const label = operationLabel(method, path);
    const operation = document.paths[path][method];
    expect(operation.description, label).toContain("仕様案（未実装）");
    expect(operation.security, label).toEqual("401" in spec.responses ? [{ CloudflareAccess: [] }] : undefined);
    expect(operation.parameters, label).toEqual(spec.parameters);
    expect(operation.responses, label).toEqual(spec.responses);
    expect(operation.requestBody, label).toEqual(spec.requestBody);

    const parameters = operation.parameters ?? [];
    for (const [, name] of path.matchAll(/\{([^}]+)\}/g)) {
      expect(parameters, label).toContainEqual(expect.objectContaining({ name, in: "path", required: true }));
    }
    for (const { name, schema, example } of parameters) {
      const validate = ajv.compile(schema);
      expect(validate(example), `${label} ${name}: ${ajv.errorsText(validate.errors)}`).toBe(true);
    }

    const payloads = Object.entries(operation.responses);
    if (operation.requestBody) {
      payloads.push(["request", operation.requestBody]);
    }
    for (const [kind, payload] of payloads) {
      const description = `${label} ${kind}`;
      const content = payload?.content?.["application/json"];
      expect(content?.schema, description).toBeDefined();
      const validate = ajv.compile({ ...content.schema, components: document.components });
      const examples = "example" in content
        ? [content.example]
        : Object.values(content.examples ?? {}).map(({ value }) => value);
      expect(examples.length, description).toBeGreaterThan(0);
      for (const example of examples) {
        expect(validate(example), `${description}: ${ajv.errorsText(validate.errors)}`).toBe(true);
      }
    }
  }
});

test("the Worker rejects requests to planned operations", async ({ request, plannedOperations }) => {
  for (const { method, probe: { url, status } } of plannedOperations) {
    const label = operationLabel(method, url);
    expect(status, `${label} matches a registered handler`).not.toBeNull();
    const response = await request.fetch(url, { method, maxRedirects: 0 });
    expect(response.status(), label).toBe(status);
    if (status === 405) {
      expect(response.headers().allow, label).toBeTruthy();
    }
    expect(await response.json(), label).toEqual({ detail: status === 404 ? "Not Found" : "Method Not Allowed" });
  }
});
