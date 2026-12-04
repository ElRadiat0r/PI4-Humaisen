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
