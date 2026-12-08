import { useState } from "react";
import { Link } from "react-router-dom";
import useResource from "../useResource";
import { apiList } from "../api";
import { createAvailability, updateAvailability, availabilityAction, deleteAvailability } from "../agenda";
import { asIso, browserTimezone, formatTime, localInput } from "../time";
import RecurrenceEditor from "./RecurrenceEditor";

export default function AvailabilityEditor({ profile }) {
  const slots = useResource(`availability/?expert_id=${profile.id}`);
  const [form, setForm] = useState({ starts_at: "", ends_at: "", note: "" });
  const [editId, setEditId] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const change = (key, value) => setForm((current) => ({ ...current, [key]: value }));
  async function action(run) {
    setPending(true); setError("");
    try { await run(); slots.reload(); }
    catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  async function save(event) {
    event.preventDefault();
    action(async () => {
      const body = { expert_id: profile.id, starts_at: asIso(form.starts_at), ends_at: asIso(form.ends_at), note: form.note };
      if (editId) await updateAvailability(editId, body); else await createAvailability(body);
      setForm({ starts_at: "", ends_at: "", note: "" }); setEditId(null);
    });
  }
  return <section>
    <h2>Availability</h2>
    <p>Enter one-off times in your browser timezone: {browserTimezone}. Saved times below use {profile.timezone}.</p>
    <form onSubmit={save} style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
      <label>Start<input type="datetime-local" value={form.starts_at} onChange={(e) => change("starts_at", e.target.value)} required /></label>
      <label>End<input type="datetime-local" value={form.ends_at} onChange={(e) => change("ends_at", e.target.value)} required /></label>
      <label>Note<input value={form.note} onChange={(e) => change("note", e.target.value)} /></label>
      <button disabled={pending}>{editId ? "Save slot changes" : "Add one-off slot"}</button>
      {editId && <button type="button" onClick={() => { setEditId(null); setForm({ starts_at: "", ends_at: "", note: "" }); }}>Cancel editing</button>}
    </form>
    {(error || slots.error) && <p role="alert">{error || slots.error}</p>}
    {!slots.data && !slots.error && <p role="status">Loading availability…</p>}
    {slots.data && apiList(slots.data).length === 0 && <p>No availability yet.</p>}
    <ul>{apiList(slots.data).map((slot) => <li key={slot.id} style={{ margin: "12px 0" }}>
      {formatTime(slot.starts_at, profile.timezone)} – {formatTime(slot.ends_at, profile.timezone)} · {slot.is_available ? "Open" : "Blocked"} {slot.note && `· ${slot.note}`}{" "}
      {slot.rule_id ? <span>Recurring rule #{slot.rule_id}</span> : <>
      <button disabled={pending} onClick={() => { setEditId(slot.id); setForm({ starts_at: localInput(slot.starts_at), ends_at: localInput(slot.ends_at), note: slot.note }); }}>Edit</button>{" "}
      <button disabled={pending} onClick={() => action(() => availabilityAction(slot.id, slot.is_available ? "block" : "unblock"))}>{slot.is_available ? "Block" : "Unblock"}</button>{" "}
      <button disabled={pending} onClick={() => action(() => deleteAvailability(slot.id))}>Remove slot</button>
      </>}
      {" "}<Link to={`/history?object_type=availabilityslot&object_id=${slot.id}`}>Slot history</Link>
    </li>)}</ul>
    <RecurrenceEditor key={`${profile.id}-${profile.timezone}`} profile={profile} changed={slots.reload} />
  </section>;
}
