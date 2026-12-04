import { useState } from "react";
import useResource from "../useResource";
import { apiList } from "../api";
import { DAYS } from "../experts";
import { saveRule, removeRule, generateRule, addException, removeException } from "../recurrence";

function RuleCard({ rule, pending, action, edit }) {
  const exceptions = useResource(`availability-rules/${rule.id}/exceptions/`);
  const [date, setDate] = useState("");
  const [reason, setReason] = useState("");
  return <article style={{ border: "1px solid #ccc", padding: 12, margin: "12px 0" }}>
    <h4>{rule.weekdays.map((day) => DAYS[day]).join(", ")} · {rule.start_time.slice(0, 5)}–{rule.end_time.slice(0, 5)}</h4>
    <p>{rule.date_from} to {rule.date_to}, {rule.timezone} · {rule.is_active ? "Active" : "Paused"}</p>
    <button disabled={pending} onClick={() => edit(rule)}>Edit rule</button>{" "}
    <button disabled={pending} onClick={() => action(() => saveRule(rule.id, { is_active: !rule.is_active }))}>{rule.is_active ? "Pause rule" : "Activate rule"}</button>{" "}
    <button disabled={pending} onClick={() => action(() => generateRule(rule.id))}>Generate future slots</button>{" "}
    <button disabled={pending} onClick={() => action(() => removeRule(rule.id))}>Remove rule</button>
    <h5>One-off unavailable dates</h5>
    {exceptions.error && <p role="alert">{exceptions.error}</p>}
    {exceptions.data && apiList(exceptions.data).length === 0 && <p>No exception for this rule.</p>}
    <ul>{apiList(exceptions.data).map((exception) => <li key={exception.id}>
      {exception.date}{exception.reason && ` · ${exception.reason}`}{" "}
      <button disabled={pending} onClick={() => action(async () => { const result = await removeException(rule.id, exception.id); exceptions.reload(); return result; })}>Restore this date</button>
    </li>)}</ul>
    <form onSubmit={(event) => {
      event.preventDefault();
      action(async () => { const result = await addException(rule.id, { date, reason }); exceptions.reload(); setDate(""); setReason(""); return result; });
    }} style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
      <label>Unavailable date ({rule.timezone})<input type="date" value={date} min={rule.date_from} max={rule.date_to} onChange={(e) => setDate(e.target.value)} required /></label>
      <label>Reason (optional)<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      <button disabled={pending || !date}>Add exception</button>
    </form>
  </article>;
}

export default function RecurrenceEditor({ profile, changed }) {
  const rules = useResource(`availability-rules/?expert_id=${profile.id}`);
  const blank = () => ({ weekdays: [0], start_time: "09:00", end_time: "12:00", date_from: "", date_to: "", timezone: profile.timezone, is_active: true });
  const [form, setForm] = useState(blank);
  const [editId, setEditId] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [generation, setGeneration] = useState(null);
  const change = (key, value) => setForm((current) => ({ ...current, [key]: value }));
  async function action(run) {
    setPending(true); setError(""); setGeneration(null);
    try {
      const result = await run();
      const details = result?.generation || (result?.created !== undefined ? result : null);
      if (details) setGeneration(details);
      rules.reload(); changed();
      return true;
    } catch (failure) { setError(failure.message); return false; }
    finally { setPending(false); }
  }
  async function submit(event) {
    event.preventDefault();
    const body = { expert_id: profile.id, weekdays: form.weekdays, start_time: form.start_time, end_time: form.end_time, timezone: form.timezone, is_active: form.is_active };
    if (form.date_from) body.date_from = form.date_from;
    if (form.date_to) body.date_to = form.date_to;
    if (await action(() => saveRule(editId, body))) { setEditId(null); setForm(blank()); }
  }
  function edit(rule) {
    setEditId(rule.id);
    setForm({ weekdays: rule.weekdays, start_time: rule.start_time.slice(0, 5), end_time: rule.end_time.slice(0, 5), date_from: rule.date_from, date_to: rule.date_to, timezone: rule.timezone, is_active: rule.is_active });
  }
  return <section>
    <h3>Weekly availability rules</h3>
    <p>Leave dates empty for the next four weeks. A rule can cover up to 90 days. Booked slots are kept when a rule changes.</p>
    <form onSubmit={submit} style={{ display: "grid", gap: 12 }}>
      <fieldset><legend>Days of the week</legend>{DAYS.map((day, index) => <label key={day} style={{ display: "inline-block", marginRight: 12 }}>
        <input type="checkbox" checked={form.weekdays.includes(index)} onChange={(e) => change("weekdays", e.target.checked ? [...form.weekdays, index].sort() : form.weekdays.filter((value) => value !== index))} /> {day}
      </label>)}</fieldset>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 12 }}>
        <label>Weekly start<input type="time" value={form.start_time} onChange={(e) => change("start_time", e.target.value)} required /></label>
        <label>Weekly end<input type="time" value={form.end_time} onChange={(e) => change("end_time", e.target.value)} required /></label>
        <label>Rule timezone<input value={form.timezone} onChange={(e) => change("timezone", e.target.value)} required /></label>
        <label>First date (optional)<input type="date" value={form.date_from} onChange={(e) => change("date_from", e.target.value)} /></label>
        <label>Last date (optional)<input type="date" value={form.date_to} onChange={(e) => change("date_to", e.target.value)} /></label>
      </div>
      <label><input type="checkbox" checked={form.is_active} onChange={(e) => change("is_active", e.target.checked)} /> Active rule</label>
      <div><button disabled={pending || !form.weekdays.length}>{editId ? "Save rule changes" : "Create weekly rule"}</button>{" "}
        {editId && <button type="button" onClick={() => { setEditId(null); setForm(blank()); }}>Cancel rule editing</button>}</div>
    </form>
    {(error || rules.error) && <p role="alert">{error || rules.error}</p>}
    {generation && <div role="status">
      <p>{generation.created} future slots created.</p>
      {generation.warnings?.length > 0 && <ul>{generation.warnings.map((warning, index) => <li key={index}>{typeof warning === "string" ? warning : JSON.stringify(warning)}</li>)}</ul>}
    </div>}
    {!rules.data && !rules.error && <p role="status">Loading weekly rules…</p>}
    {rules.data && apiList(rules.data).length === 0 && <p>No weekly rule yet.</p>}
    {apiList(rules.data).map((rule) => <RuleCard key={rule.id} rule={rule} pending={pending} action={action} edit={edit} />)}
  </section>;
}
