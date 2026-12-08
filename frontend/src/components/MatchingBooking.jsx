import { useState } from "react";
import { Link } from "react-router-dom";
import useResource from "../useResource";
import { api, apiList } from "../api";
import { bookAppointment, bookImmediateAppointment, matchExperts, bookableMatchingSlots, matchingCriteria } from "../agenda";
import { LEVELS } from "../experts";
import { asIso, browserTimezone, formatTime } from "../time";

export default function MatchingBooking({ projectId, booked }) {
  const skills = useResource("skills/");
  const profiles = useResource("experts/");
  const [required, setRequired] = useState([]);
  const [minimumLevel, setMinimumLevel] = useState(1);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [results, setResults] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  async function search(event) {
    event.preventDefault(); setPending(true); setError(""); setMessage(""); setResults(null);
    try {
      const body = { ...matchingCriteria(required, minimumLevel), starts_at: asIso(start), ends_at: asIso(end) };
      const [matches, slots] = await Promise.all([matchExperts(body), api("availability/")]);
      setResults({ mode: "scheduled", matches: matches.results, slots: apiList(slots), starts_at: body.starts_at, ends_at: body.ends_at });
    } catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  async function searchNow() {
    setPending(true); setError(""); setMessage(""); setResults(null);
    try {
      const criteria = matchingCriteria(required, minimumLevel);
      const [matches, slots] = await Promise.all([matchExperts({ ...criteria, available_now: true }), api("availability/")]);
      setResults({ mode: "immediate", criteria, matches: matches.results, slots: apiList(slots), starts_at: matches.server_time, ends_at: matches.ends_at, duration_minutes: matches.duration_minutes });
    } catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  async function book(expertId, slotId) {
    setPending(true); setError("");
    try {
      if (results.mode === "immediate") {
        await bookImmediateAppointment({ project_id: Number(projectId), expert_id: expertId, slot: slotId, ...results.criteria });
      } else {
        await bookAppointment({ project_id: Number(projectId), expert_id: expertId, slot: slotId, starts_at: results.starts_at, ends_at: results.ends_at });
      }
      setMessage("Appointment booked."); setResults(null); booked();
    } catch (failure) { setError(failure.message); if (failure.status === 409) setResults(null); }
    finally { setPending(false); }
  }
  return <section>
    <h2>Find an expert and book</h2>
    <form onSubmit={search} style={{ display: "grid", gap: 12 }}>
      <fieldset disabled={pending}><legend>Required skills</legend>
        {apiList(skills.data).map((skill) => <label key={skill.id} style={{ display: "inline-block", marginRight: 12 }}><input type="checkbox" checked={required.includes(skill.name)} onChange={(e) => { setResults(null); setRequired((current) => e.target.checked ? [...current, skill.name] : current.filter((name) => name !== skill.name)); }} /> {skill.name}</label>)}
        {skills.data && apiList(skills.data).length === 0 && <p>No skill is available yet.</p>}
      </fieldset>
      <label>Minimum expert level<select disabled={pending} value={minimumLevel} onChange={(e) => { setResults(null); setMinimumLevel(Number(e.target.value)); }}>{LEVELS.map(([level, name]) => <option key={level} value={level}>{name}</option>)}</select></label>
      <button type="button" disabled={pending || !required.length} onClick={searchNow}>Find an expert now (10 minutes)</button>
      <p>Search and appointment times use {browserTimezone}. Only your requested interval is reserved.</p>
      <label>From<input disabled={pending} type="datetime-local" value={start} onChange={(e) => { setResults(null); setStart(e.target.value); }} required /></label>
      <label>Until<input disabled={pending} type="datetime-local" value={end} onChange={(e) => { setResults(null); setEnd(e.target.value); }} required /></label>
      <button disabled={pending || !required.length}>{pending ? "Please wait…" : "Find available experts"}</button>
    </form>
    {(error || skills.error || profiles.error) && <p role="alert">{error || skills.error || profiles.error}</p>}
    {message && <p role="status">{message} <Link to="/appointments">My appointments</Link></p>}
    {results?.mode === "immediate" && <p>Available now for a {results.duration_minutes}-minute appointment. The server confirms its start time when you reserve.</p>}
    {results?.matches.length === 0 && <p>{results.mode === "immediate" ? "No expert currently has a free 10-minute interval for these criteria." : "No expert matches these skills and times."}</p>}
    {results?.matches.map((match) => {
      const expert = apiList(profiles.data).find((item) => item.id === match.expert_id);
      const slots = bookableMatchingSlots(match, results.slots, results.starts_at, results.ends_at);
      return <article key={match.expert_id} style={{ border: "1px solid #ccc", padding: 12, margin: "12px 0" }}>
        <h3>{expert?.display_name || `Expert #${match.expert_id}`} · score {match.score}/100</h3>
        <p>{match.justification}</p>
        {slots.length === 0 && <p>Availability changed. Search again for current slots.</p>}
        <ul>{slots.map((slot) => <li key={slot.id}>
          {formatTime(results.starts_at)} – {formatTime(results.ends_at)} ({browserTimezone}){" "}
          <button disabled={pending} onClick={() => book(match.expert_id, slot.id)}>{results.mode === "immediate" ? "Reserve now for 10 minutes" : "Book this interval"}</button>
        </li>)}</ul>
      </article>;
    })}
  </section>;
}
