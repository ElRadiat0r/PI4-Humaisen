import { useState } from "react";
import { Link } from "react-router-dom";
import useResource from "../useResource";
import { apiList } from "../api";
import { useSession } from "../components/SessionProvider";
import { cancelAppointment, getRescheduleAlternatives, rescheduleFromAlternative, transitionConsultation } from "../agenda";
import { asIso, browserTimezone, formatTime } from "../time";

function AppointmentCard({ appointment, consultation, project, expert, user, updated }) {
  const [target, setTarget] = useState("");
  const [newStart, setNewStart] = useState("");
  const [newEnd, setNewEnd] = useState("");
  const [alternatives, setAlternatives] = useState(null);
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  async function action(run) {
    setPending(true); setError("");
    try { await run(); setAlternatives(null); setTarget(""); }
    catch (failure) { setError(failure.message); }
    finally { setPending(false); updated(); }
  }
  async function findAlternatives(event) {
    event.preventDefault(); setPending(true); setError(""); setAlternatives(null); setTarget("");
    try {
      if (Boolean(newStart) !== Boolean(newEnd)) throw new Error("Supply both requested times, or leave both empty.");
      const interval = newStart ? { starts_at: asIso(newStart), ends_at: asIso(newEnd) } : {};
      const response = await getRescheduleAlternatives(appointment.id, interval);
      setAlternatives(response.results);
    } catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  function changeWindow(setter, value) { setter(value); setAlternatives(null); setTarget(""); }
  const planned = appointment.status === "confirmed" && consultation?.status === "planned";
  return <article style={{ border: "1px solid #ccc", borderRadius: 8, padding: 16, margin: "16px 0" }}>
    <h2><Link to={`/projects/${appointment.project_id}`}>{project?.title || `Dossier #${appointment.project_id}`}</Link></h2>
    <p>Expert: {expert?.display_name || `#${appointment.expert_id}`} · Appointment: {appointment.status}</p>
    <p><Link to={`/history?appointment_id=${appointment.id}`}>Appointment history</Link></p>
    {appointment.starts_at && appointment.ends_at ? <p>{formatTime(appointment.starts_at)} – {formatTime(appointment.ends_at)} ({browserTimezone})</p> : <p>Appointment times are unavailable. Refresh to try again.</p>}
    {appointment.cancellation_reason && <p>Cancellation reason: {appointment.cancellation_reason}</p>}
    {error && <p role="alert">{error}</p>}
    {planned && <>
      <form onSubmit={findAlternatives}>
        <p>Leave both dates empty to find options of the current appointment duration. Times use {browserTimezone}.</p>
        <label>Requested new start<input disabled={pending} type="datetime-local" value={newStart} onChange={(e) => changeWindow(setNewStart, e.target.value)} /></label>{" "}
        <label>Requested new end<input disabled={pending} type="datetime-local" value={newEnd} onChange={(e) => changeWindow(setNewEnd, e.target.value)} /></label>{" "}
        <button disabled={pending}>Find rescheduling options</button>
      </form>
      {alternatives?.length === 0 && <p>No reservable alternative matches these times.</p>}
      {alternatives?.length > 0 && <div style={{ margin: "12px 0" }}>
        <label>Alternative interval<select value={target} disabled={pending} onChange={(e) => setTarget(e.target.value)}>
          <option value="">Choose an available alternative</option>
          {alternatives.map((item, index) => <option key={`${item.slot_id}-${item.starts_at}-${item.ends_at}`} value={index}>{formatTime(item.starts_at)} – {formatTime(item.ends_at)}</option>)}
        </select></label>{" "}
        <button disabled={pending || target === ""} onClick={() => action(() => rescheduleFromAlternative(appointment.id, alternatives[Number(target)]))}>Reschedule</button>
      </div>}
      <form onSubmit={(event) => { event.preventDefault(); action(() => cancelAppointment(appointment.id, reason)); }} style={{ margin: "12px 0" }}>
        <label>Cancellation reason (optional)<input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={2000} /></label>{" "}
        <button disabled={pending}>Cancel appointment</button>
      </form>
    </>}
    {consultation && <section>
      <h3>Consultation #{consultation.id}</h3><p>Status: {consultation.status}</p>
      {consultation.started_at && <p>Started: {formatTime(consultation.started_at)}</p>}
      {consultation.completed_at && <p>Completed: {formatTime(consultation.completed_at)}</p>}
      {user.role === "humai" && planned && <button disabled={pending} onClick={() => action(() => transitionConsultation(consultation.id, "start"))}>Start consultation</button>}
      {user.role === "humai" && consultation.status === "in_progress" && <button disabled={pending} onClick={() => action(() => transitionConsultation(consultation.id, "complete"))}>Complete consultation</button>}
    </section>}
  </article>;
}

export default function Appointments() {
  const { user } = useSession();
  const appointments = useResource("appointments/");
  const consultations = useResource("consultations/");
  const projects = useResource("projects/");
  const experts = useResource("experts/");
  const error = appointments.error || consultations.error || projects.error || experts.error;
  const reload = () => { appointments.reload(); consultations.reload(); projects.reload(); };
  return <main style={{ maxWidth: 850, margin: "24px auto" }}>
    <h1>Appointments and consultations</h1><button onClick={reload}>Refresh</button>
    {error && <p role="alert">{error}</p>}
    {!appointments.data && !appointments.error && <p role="status">Loading appointments…</p>}
    {appointments.data && apiList(appointments.data).length === 0 && <p>No appointment yet.</p>}
    {apiList(appointments.data).map((appointment) => <AppointmentCard key={appointment.id} appointment={appointment}
      consultation={apiList(consultations.data).find((item) => item.id === appointment.consultation_id)}
      project={apiList(projects.data).find((item) => item.id === appointment.project_id)}
      expert={apiList(experts.data).find((item) => item.id === appointment.expert_id)} user={user} updated={reload} />)}
  </main>;
}
