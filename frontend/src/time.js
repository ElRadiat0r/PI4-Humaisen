export const browserTimezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
export const formatTime = (iso, timezone = browserTimezone) => new Date(iso).toLocaleString(undefined, { timeZone: timezone, dateStyle: "medium", timeStyle: "short" });
export function localInput(iso) {
  const date = new Date(iso);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
export function asIso(value) {
  if (!value) throw new Error("Choose a date and time.");
  const date = new Date(value);
  if (!Number.isFinite(date.getTime()) || localInput(date) !== value.slice(0, 16)) throw new Error("This local time is invalid or does not exist in your timezone.");
  return date.toISOString();
}
