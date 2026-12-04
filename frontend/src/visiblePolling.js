/** Poll only while the application tab is visible; no background delivery service. */
export function startVisiblePolling(request, {
  document: page = globalThis.document,
  setInterval: schedule = globalThis.setInterval,
  clearInterval: unschedule = globalThis.clearInterval,
  intervalMs = 60000,
} = {}) {
  let stopped = false;
  let running = false;
  let timer = null;
  const tick = async () => {
    if (stopped || running || page.visibilityState !== "visible") return;
    running = true;
    try { await request(); }
    finally { running = false; }
  };
  const visibility = () => {
    if (timer !== null) unschedule(timer);
    timer = null;
    if (!stopped && page.visibilityState === "visible") {
      void tick();
      timer = schedule(tick, intervalMs);
    }
  };
  page.addEventListener("visibilitychange", visibility);
  visibility();
  return () => {
    stopped = true;
    if (timer !== null) unschedule(timer);
    page.removeEventListener("visibilitychange", visibility);
  };
}
