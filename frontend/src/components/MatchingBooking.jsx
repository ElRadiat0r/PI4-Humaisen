import { useState } from "react";
import { Link } from "react-router-dom";
import useResource from "../useResource";
import { api, apiList } from "../api";
import { bookAppointment, matchExperts, bookableMatchingSlots, matchingCriteria } from "../agenda";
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
      setResults({ matches: matches.results, slots: apiList(slots), starts_at: body.starts_at, ends_at: body.ends_at });
    } catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  async function book(expertId, slotId) {
    setPending(true); setError("");
    try {
      await bookAppointment({ project_id: Number(projectId), expert_id: expertId, slot: slotId, starts_at: results.starts_at, ends_at: results.ends_at });
      setMessage("Appointment booked."); setResults(null); booked();
    } catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  return <section>
    <h2>Find an expert and book</h2>
    <form onSubmit={search} style={{ display: "grid", gap: 12 }}>
      <fieldset><legend>Required skills</legend>
        {apiList(skills.data).map((skill) => <label key={skill.id} style={{ display: "inline-block", marginRight: 12 }}><input type="checkbox" checked={required.includes(skill.name)} onChange={(e) => setRequired((current) => e.target.checked ? [...current, skill.name] : current.filter((name) => name !== skill.name))} /> {skill.name}</label>)}
        {skills.data && apiList(skills.data).length === 0 && <p>No skill is available yet.</p>}
      </fieldset>
      <label>Minimum expert level<select value={minimumLevel} onChange={(e) => setMinimumLevel(Number(e.target.value))}>{LEVELS.map(([level, name]) => <option key={level} value={level}>{name}</option>)}</select></label>
      <p>Search and appointment times use {browserTimezone}. Only your requested interval is reserved.</p>
      <label>From<input type="datetime-local" value={start} onChange={(e) => setStart(e.target.value)} required /></label>
      <label>Until<input type="datetime-local" value={end} onChange={(e) => setEnd(e.target.value)} required /></label>
      <button disabled={pending || !required.length}>{pending ? "Please wait…" : "Find available experts"}</button>
    </form>
    {(error || skills.error || profiles.error) && <p role="alert">{error || skills.error || profiles.error}</p>}
    {message && <p role="status">{message} <Link to="/appointments">My appointments</Link></p>}
    {results?.matches.length === 0 && <p>No expert matches these skills and times.</p>}
    {results?.matches.map((match) => {
      const expert = apiList(profiles.data).find((item) => item.id === match.expert_id);
      const slots = bookableMatchingSlots(match, results.slots, results.starts_at, results.ends_at);
      return <article key={match.expert_id} style={{ border: "1px solid #ccc", padding: 12, margin: "12px 0" }}>
        <h3>{expert?.display_name || `Expert #${match.expert_id}`} · score {match.score}/100</h3>
        <p>{match.justification}</p>
        {slots.length === 0 && <p>Availability changed. Search again for current slots.</p>}
        <ul>{slots.map((slot) => <li key={slot.id}>
          {formatTime(results.starts_at)} – {formatTime(results.ends_at)} ({browserTimezone}){" "}
          <button disabled={pending} onClick={() => book(match.expert_id, slot.id)}>Book this interval</button>
        </li>)}</ul>
      </article>;
    })}
  </section>;
}
