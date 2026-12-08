import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";

const values = new Map();
globalThis.localStorage = {
  getItem: (key) => values.get(key) ?? null,
  setItem: (key, value) => values.set(key, String(value)),
  removeItem: (key) => values.delete(key),
};
const { api, saveTokens } = await import("../src/api.js");
const auth = await import("../src/auth.js");
const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
beforeEach(() => values.clear());

test("JSON strings and objects both use the JSON content type", async () => {
  const calls = [];
  globalThis.fetch = async (url, options) => { calls.push({ url, options }); return json({ id: 1 }); };
  await api("projects/", { method: "POST", body: { title: "Synthetic test" } });
  await api("projects/", { method: "POST", body: JSON.stringify({ title: "Already encoded" }) });
  assert.equal(calls[0].options.headers.get("Content-Type"), "application/json");
  assert.equal(calls[1].options.headers.get("Content-Type"), "application/json");
  assert.equal(JSON.parse(calls[0].options.body).title, "Synthetic test");
});

test("multipart preserves the browser-generated boundary and sends the JWT", async () => {
  saveTokens({ access: "access-test", refresh: "refresh-test" });
  globalThis.fetch = async (_url, options) => {
    assert.equal(options.headers.get("Content-Type"), null);
    assert.equal(options.headers.get("Authorization"), "Bearer access-test");
    assert.ok(options.body instanceof FormData);
    return json({ id: 3 });
  };
  const form = new FormData();
  form.append("file", new Blob(["Synthetic test file"]), "test.txt");
  await api("projects/1/attachments/", { method: "POST", body: form });
});

test("expired access refreshes once, rotates tokens and retries", async () => {
  saveTokens({ access: "expired", refresh: "refresh-old" });
  let resourceCalls = 0;
  globalThis.fetch = async (url, options) => {
    if (url.endsWith("auth/token/refresh/")) {
      assert.equal(options.headers.get("Content-Type"), "application/json");
      assert.deepEqual(JSON.parse(options.body), { refresh: "refresh-old" });
      return json({ access: "fresh", refresh: "rotated" });
    }
    resourceCalls += 1;
    return options.headers.get("Authorization") === "Bearer fresh" ? json({ id: 1 }) : json({ detail: "Expired" }, 401);
  };
  assert.deepEqual(await api("projects/1/"), { id: 1 });
  assert.equal(resourceCalls, 2);
  assert.equal(localStorage.getItem("humaisenRefresh"), "rotated");
});

test("concurrent expired requests share a refresh instead of rotating twice", async () => {
  saveTokens({ access: "expired", refresh: "old" });
  let refreshes = 0;
  globalThis.fetch = async (url, options) => {
    if (url.endsWith("auth/token/refresh/")) {
      refreshes += 1;
      await new Promise((done) => setTimeout(done, 10));
      return json({ access: "fresh", refresh: "new" });
    }
    return options.headers.get("Authorization") === "Bearer fresh" ? json([]) : json({}, 401);
  };
  await Promise.all([api("projects/"), api("experts/")]);
  assert.equal(refreshes, 1);
});

test("invalid refresh clears the session and exposes the 401", async () => {
  saveTokens({ access: "expired", refresh: "invalid" });
  localStorage.setItem("currentUser", JSON.stringify({ role: "client" }));
  globalThis.fetch = async () => json({ detail: "Session expired" }, 401);
  await assert.rejects(api("projects/"), (error) => error.status === 401);
  assert.equal(localStorage.getItem("humaisenAccess"), null);
  assert.equal(localStorage.getItem("currentUser"), null);
});

test("a forbidden action displays its server error without logging the user out", async () => {
  saveTokens({ access: "valid", refresh: "valid-refresh" });
  globalThis.fetch = async () => json({ detail: "Not your dossier" }, 403);
  await assert.rejects(api("projects/1/"), (error) => error.status === 403 && error.message === "Not your dossier");
  assert.equal(localStorage.getItem("humaisenAccess"), "valid");
});

test("registration and login call the server and never store a password", async () => {
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, body: JSON.parse(options.body) });
    return url.endsWith("login/") ? json({ user: { id: 7, email: "test@example.test", role: "client" }, tokens: { access: "a", refresh: "r" } }) : json({ user: { id: 7 } }, 201);
  };
  await auth.register("test@example.test", "SyntheticPassword123!", "client");
  await auth.login("test@example.test", "SyntheticPassword123!");
  assert.equal(calls.length, 2);
  assert.ok(calls[0].url.endsWith("auth/register/"));
  assert.equal(auth.getCurrentUser().id, 7);
  assert.equal(localStorage.getItem("users"), null);
  assert.ok(!localStorage.getItem("currentUser").includes("SyntheticPassword"));
});

test("logout calls the blacklist endpoint and clears local state even offline", async () => {
  saveTokens({ access: "a", refresh: "r" });
  globalThis.fetch = async (url) => { assert.ok(url.endsWith("auth/logout/")); throw new Error("offline"); };
  await assert.rejects(auth.logout(), /offline/);
  assert.equal(auth.getCurrentUser(), null);
  assert.equal(localStorage.getItem("humaisenRefresh"), null);
});

test("an obsolete refresh network failure cannot clear a newer login", async () => {
  saveTokens({ access: "old", refresh: "old-refresh" });
  let rejectRefresh;
  globalThis.fetch = async (url) => url.endsWith("auth/token/refresh/") ? new Promise((_resolve, reject) => { rejectRefresh = reject; }) : json({}, 401);
  const pending = api("projects/");
  while (!rejectRefresh) await new Promise((done) => setTimeout(done, 0));
  saveTokens({ access: "new", refresh: "new-refresh" });
  rejectRefresh(new Error("old network request failed"));
  await assert.rejects(pending, /old network/);
  assert.equal(localStorage.getItem("humaisenAccess"), "new");
});

test("a delayed session check cannot replace a newer login", async () => {
  saveTokens({ access: "old", refresh: "old-r" });
  localStorage.setItem("currentUser", JSON.stringify({ id: 1, role: "client" }));
  let finish;
  globalThis.fetch = async () => new Promise((resolve) => { finish = resolve; });
  const pending = auth.verifySession();
  saveTokens({ access: "new", refresh: "new-r" });
  localStorage.setItem("currentUser", JSON.stringify({ id: 2, role: "humai" }));
  finish(json({ id: 1, role: "client" }));
  assert.equal((await pending).id, 2);
  assert.equal(auth.getCurrentUser().id, 2);
});

test("a delayed forbidden session check cannot remove a newer login", async () => {
  saveTokens({ access: "old", refresh: "old-r" });
  localStorage.setItem("currentUser", JSON.stringify({ id: 1, role: "client" }));
  let finish;
  globalThis.fetch = async () => new Promise((resolve) => { finish = resolve; });
  const pending = auth.verifySession();
  saveTokens({ access: "new", refresh: "new-r" });
  localStorage.setItem("currentUser", JSON.stringify({ id: 2, role: "humai" }));
  finish(json({ detail: "Old request forbidden" }, 403));
  await assert.rejects(pending, (error) => error.status === 403);
  assert.equal(auth.getCurrentUser().id, 2);
});

test("project helpers use server fields, multipart upload and protected download", async () => {
  const projects = await import("../src/projects.js");
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return url.endsWith("download/") ? new Response("synthetic file") : json({ id: 4 }, 201);
  };
  await projects.createProject({ title: "A draft", domain: "IT", consent_ai_analysis: false });
  await projects.uploadAttachment(4, new Blob(["synthetic upload"]));
  const blob = await projects.downloadAttachment(4, 8);
  assert.equal(JSON.parse(calls[0].options.body).domain, "IT");
  assert.ok(calls[1].options.body instanceof FormData);
  assert.ok(calls[2].url.endsWith("projects/4/attachments/8/download/"));
  assert.equal(await blob.text(), "synthetic file");
});

test("booking and consultation actions use server IDs and no invented consultation ID", async () => {
  const agenda = await import("../src/agenda.js");
  const calls = [];
  globalThis.fetch = async (url, options) => { calls.push({ url, options }); return json({ id: 8 }); };
  await agenda.bookAppointment({ project_id: 4, expert_id: 5, slot: 6 });
  await agenda.rescheduleAppointment(8, 9);
  await agenda.cancelAppointment(8, "Client unavailable");
  await agenda.transitionConsultation(12, "start");
  assert.deepEqual(JSON.parse(calls[0].options.body), { project_id: 4, expert_id: 5, slot: 6 });
  assert.deepEqual(JSON.parse(calls[1].options.body), { slot_id: 9 });
  assert.ok(calls[3].url.endsWith("consultations/12/start/"));
});

test("matching offers only server-approved slots covering the requested interval", async () => {
  const { bookableMatchingSlots } = await import("../src/agenda.js");
  const slots = [
    { id: 1, expert_id: 5, is_available: true, starts_at: "2030-01-01T09:00:00Z", ends_at: "2030-01-01T17:00:00Z" },
    { id: 2, expert_id: 5, is_available: true, starts_at: "2030-01-01T13:00:00Z", ends_at: "2030-01-01T14:00:00Z" },
  ];
  assert.deepEqual(bookableMatchingSlots({ expert_id: 5, slot_ids: [2] }, slots, "2030-01-01T13:00:00Z", "2030-01-01T14:00:00Z").map((slot) => slot.id), [2]);
  assert.deepEqual(bookableMatchingSlots({ expert_id: 5 }, slots, "2030-01-01T13:00:00Z", "2030-01-01T14:00:00Z"), []);
});

test("booking and rescheduling preserve a requested subwindow rather than the availability span", async () => {
  const { bookAppointment, rescheduleAppointment } = await import("../src/agenda.js");
  const calls = [];
  globalThis.fetch = async (url, options) => { calls.push({ url, options }); return json({ id: 8 }); };
  const window = { starts_at: "2030-01-01T10:00:00Z", ends_at: "2030-01-01T11:00:00Z" };
  await bookAppointment({ project_id: 4, expert_id: 5, slot: 6, ...window });
  await rescheduleAppointment(8, 6, window);
  assert.deepEqual(JSON.parse(calls[0].options.body), { project_id: 4, expert_id: 5, slot: 6, ...window });
  assert.deepEqual(JSON.parse(calls[1].options.body), { slot_id: 6, ...window });
});

test("matching sends the selected minimum expert level and defaults to Confirmed", async () => {
  const { matchingCriteria, matchExperts } = await import("../src/agenda.js");
  assert.equal(matchingCriteria(["Python"]).min_level, 1);
  globalThis.fetch = async (_url, options) => {
    assert.deepEqual(JSON.parse(options.body), { required_skills: ["Python"], min_level: 2 });
    return json({ results: [] });
  };
  await matchExperts(matchingCriteria(["Python"], "2"));
  assert.throws(() => matchingCriteria(["Python"], 4), /between 1 and 3/);
});

test("available-now search and reservation use server time without sending browser timestamps", async () => {
  const { matchExperts, matchingCriteria, bookImmediateAppointment } = await import("../src/agenda.js");
  const calls = [];
  globalThis.fetch = async (url, options) => {
    calls.push({ url, body: JSON.parse(options.body) });
    return json({ server_time: "2030-01-01T10:00:00Z", ends_at: "2030-01-01T10:10:00Z", duration_minutes: 10, results: [] });
  };
  const criteria = matchingCriteria(["Python"], 2);
  const result = await matchExperts({ ...criteria, available_now: true });
  await bookImmediateAppointment({ project_id: 4, expert_id: 5, slot: 6, ...criteria, starts_at: "1900-01-01T00:00:00Z" });
  assert.equal(result.duration_minutes, 10);
  assert.deepEqual(calls[0].body, { required_skills: ["Python"], min_level: 2, available_now: true });
  assert.ok(calls[1].url.endsWith("appointments/immediate/"));
  assert.deepEqual(calls[1].body, { project_id: 4, expert_id: 5, slot: 6, required_skills: ["Python"], min_level: 2 });
});

test("rescheduling asks the server for alternatives and submits the selected exact interval", async () => {
  const { getRescheduleAlternatives, rescheduleFromAlternative } = await import("../src/agenda.js");
  const alternative = { slot_id: 7, starts_at: "2030-01-01T10:00:00+01:00", ends_at: "2030-01-01T10:30:00+01:00" };
  const calls = [];
  globalThis.fetch = async (url, options) => { calls.push({ url, options }); return json({ results: [alternative] }); };
  const response = await getRescheduleAlternatives(8, { starts_at: alternative.starts_at, ends_at: alternative.ends_at });
  await rescheduleFromAlternative(8, response.results[0]);
  const query = new URL(calls[0].url);
  assert.ok(query.pathname.endsWith("appointments/8/alternatives/"));
  assert.equal(query.searchParams.get("starts_at"), alternative.starts_at);
  assert.deepEqual(JSON.parse(calls[1].options.body), alternative);
});

test("agenda history uses a read-only scoped request and hides non-structural metadata", async () => {
  const { historyPath, visibleHistoryMetadata, historyValue } = await import("../src/history.js");
  globalThis.fetch = async (url, options) => {
    assert.ok(url.endsWith("agenda-history/?appointment_id=8&object_type=appointment"));
    assert.equal(options.method, undefined);
    return json([]);
  };
  await api(historyPath({ appointment_id: 8, object_type: "appointment" }));
  assert.deepEqual(visibleHistoryMetadata({ status: "confirmed", changed_fields: ["note"], note: "Private note", reason: "Private reason", jwt: "private-token" }), [["status", "confirmed"], ["changed_fields", ["note"]]]);
  assert.equal(historyValue(false), "No");
  assert.equal(historyValue(["manual_blocked"]), "Availability blocking");
});

test("one-off datetime inputs convert to explicit ISO offsets and reject invalid dates", async () => {
  const { asIso, localInput } = await import("../src/time.js");
  const local = "2030-01-15T10:30";
  assert.ok(asIso(local).endsWith("Z"));
  assert.equal(localInput(asIso(local)), local);
  assert.throws(() => asIso("not a date"), /invalid/);
});

test("weekly rule and exception helpers preserve local dates and the explicit timezone", async () => {
  const recurrence = await import("../src/recurrence.js");
  const calls = [];
  globalThis.fetch = async (url, options) => { calls.push({ url, options }); return json({ id: 8 }); };
  await recurrence.saveRule(null, { expert_id: 5, weekdays: [0, 2], start_time: "09:00", end_time: "12:00", timezone: "Europe/Paris", date_from: "2030-01-01", date_to: "2030-01-28" });
  await recurrence.addException(8, { date: "2030-01-07", reason: "Unavailable" });
  await recurrence.removeException(8, 12);
  await recurrence.generateRule(8);
  assert.equal(JSON.parse(calls[0].options.body).timezone, "Europe/Paris");
  assert.deepEqual(JSON.parse(calls[0].options.body).weekdays, [0, 2]);
  assert.equal(JSON.parse(calls[1].options.body).date, "2030-01-07");
  assert.equal(calls[2].options.method, "DELETE");
  assert.ok(calls[3].url.endsWith("availability-rules/8/generate/"));
});

test("notifications load from the authenticated endpoint and marking read is server-side", async () => {
  const notifications = await import("../src/notifications.js");
  const calls = [];
  saveTokens({ access: "recipient", refresh: "recipient-r" });
  globalThis.fetch = async (url, options) => { calls.push({ url, options }); return json({ id: 8, read_at: "2030-01-01T10:00:00Z" }); };
  await notifications.loadNotifications();
  await notifications.readNotification(8);
  assert.ok(calls[0].url.endsWith("notifications/"));
  assert.equal(calls[0].options.headers.get("Authorization"), "Bearer recipient");
  assert.ok(calls[1].url.endsWith("notifications/8/read/"));
  assert.equal(calls[1].options.method, "POST");
});

test("relative source imports match real filename case for Linux builds", () => {
  const root = resolve("src");
  const walk = (path) => readdirSync(path, { withFileTypes: true }).flatMap((entry) => entry.isDirectory() ? walk(join(path, entry.name)) : [join(path, entry.name)]);
  for (const file of walk(root).filter((path) => /\.(js|jsx)$/i.test(path))) {
    for (const match of readFileSync(file, "utf8").matchAll(/(?:from\s+|import\s*)["'](\.[^"']+)["']/g)) {
      const base = resolve(dirname(file), match[1]);
      const parent = dirname(base);
      const leaf = relative(parent, base);
      const names = readdirSync(parent);
      assert.ok([leaf, `${leaf}.js`, `${leaf}.jsx`].some((candidate) => names.includes(candidate)), `${file}: ${match[1]} has incorrect case or is missing`);
    }
  }
});
