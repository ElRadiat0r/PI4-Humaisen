import assert from "node:assert/strict";
import { test } from "node:test";
import { startVisiblePolling } from "../src/visiblePolling.js";

const flush = () => new Promise((done) => setTimeout(done, 0));
function environment(visibilityState = "visible") {
  const listeners = new Map();
  const timers = new Map();
  let id = 0;
  return {
    document: { visibilityState, addEventListener: (name, action) => listeners.set(name, action), removeEventListener: (name) => listeners.delete(name) },
    setInterval: (action, delay) => { const key = ++id; timers.set(key, { action, delay }); return key; },
    clearInterval: (key) => timers.delete(key), listeners, timers,
  };
}

test("reminders refresh initially and every 60s only while visible, with cleanup", async () => {
  const env = environment();
  let calls = 0;
  const stop = startVisiblePolling(async () => { calls += 1; }, env);
  assert.equal(calls, 1);
  assert.equal([...env.timers.values()][0].delay, 60000);
  await flush();
  await [...env.timers.values()][0].action();
  assert.equal(calls, 2);
  env.document.visibilityState = "hidden";
  env.listeners.get("visibilitychange")();
  assert.equal(env.timers.size, 0);
  env.document.visibilityState = "visible";
  env.listeners.get("visibilitychange")();
  assert.equal(calls, 3);
  stop();
  assert.equal(env.listeners.size, 0);
  assert.equal(env.timers.size, 0);
});

test("hidden tabs do not start a request or polling timer", () => {
  const env = environment("hidden");
  let calls = 0;
  const stop = startVisiblePolling(async () => { calls += 1; }, env);
  assert.equal(calls, 0);
  assert.equal(env.timers.size, 0);
  stop();
});

test("a slow refresh is not duplicated by another timer tick", async () => {
  const env = environment();
  let finish;
  let calls = 0;
  const stop = startVisiblePolling(() => { calls += 1; return new Promise((done) => { finish = done; }); }, env);
  await [...env.timers.values()][0].action();
  assert.equal(calls, 1);
  finish();
  await flush();
  const second = [...env.timers.values()][0].action();
  assert.equal(calls, 2);
  finish(); await second; stop();
});
