import { useState } from "react";
import { Link } from "react-router-dom";
import useResource from "../useResource";
import { apiList } from "../api";
import { useSession } from "../components/SessionProvider";
import { cancelAppointment, rescheduleAppointment, transitionConsultation } from "../agenda";
import { asIso, browserTimezone, formatTime, localInput } from "../time";

function AppointmentCard({ appointment, consultation, slots, project, expert, user, updated }) {
  const [target, setTarget] = useState("");
  const [newStart, setNewStart] = useState("");
  const [newEnd, setNewEnd] = useState("");
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  async function action(run) {
    setPending(true); setError("");
    try { await run(); }
    catch (failure) { setError(failure.message); }
    finally { setPending(false); updated(); }
  }
  const planned = appointment.status === "confirmed" && consultation?.status === "planned";
  const alternatives = slots.filter((item) => item.expert_id === appointment.expert_id && item.is_available && new Date(item.ends_at) > new Date());
  return <article style={{ border: "1px solid #ccc", borderRadius: 8, padding: 16, margin: "16px 0" }}>
    <h2><Link to={`/projects/${appointment.project_id}`}>{project?.title || `Dossier #${appointment.project_id}`}</Link></h2>
    <p>Expert: {expert?.display_name || `#${appointment.expert_id}`} · Appointment: {appointment.status}</p>
    {appointment.starts_at && appointment.ends_at ? <p>{formatTime(appointment.starts_at)} – {formatTime(appointment.ends_at)} ({browserTimezone})</p> : <p>Appointment times are unavailable. Refresh to try again.</p>}
    {appointment.cancellation_reason && <p>Cancellation reason: {appointment.cancellation_reason}</p>}
    {error && <p role="alert">{error}</p>}
    {planned && <>
      <form onSubmit={(event) => { event.preventDefault(); action(() => rescheduleAppointment(appointment.id, Number(target), { starts_at: asIso(newStart), ends_at: asIso(newEnd) })); }}>
        <label>Availability window<select value={target} onChange={(e) => {
          setTarget(e.target.value);
          const chosen = alternatives.find((item) => item.id === Number(e.target.value));
          setNewStart(chosen ? localInput(chosen.starts_at) : ""); setNewEnd(chosen ? localInput(chosen.ends_at) : "");
        }} required>
          <option value="">Choose an availability window</option>
          {alternatives.map((item) => <option key={item.id} value={item.id}>{formatTime(item.starts_at)} – {formatTime(item.ends_at)}</option>)}
        </select></label>{" "}
        <label>New start<input type="datetime-local" value={newStart} onChange={(e) => setNewStart(e.target.value)} required /></label>{" "}
        <label>New end<input type="datetime-local" value={newEnd} onChange={(e) => setNewEnd(e.target.value)} required /></label>{" "}
        <button disabled={pending || !target}>Reschedule</button>
      </form>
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
  const slots = useResource("availability/");
  const projects = useResource("projects/");
  const experts = useResource("experts/");
  const error = appointments.error || consultations.error || slots.error || projects.error || experts.error;
  const reload = () => { appointments.reload(); consultations.reload(); slots.reload(); projects.reload(); };
  return <main style={{ maxWidth: 850, margin: "24px auto" }}>
    <h1>Appointments and consultations</h1><button onClick={reload}>Refresh</button>
    {error && <p role="alert">{error}</p>}
    {!appointments.data && !appointments.error && <p role="status">Loading appointments…</p>}
    {appointments.data && apiList(appointments.data).length === 0 && <p>No appointment yet.</p>}
    {apiList(appointments.data).map((appointment) => <AppointmentCard key={appointment.id} appointment={appointment}
      slots={apiList(slots.data)}
      consultation={apiList(consultations.data).find((item) => item.id === appointment.consultation_id)}
      project={apiList(projects.data).find((item) => item.id === appointment.project_id)}
      expert={apiList(experts.data).find((item) => item.id === appointment.expert_id)} user={user} updated={reload} />)}
  </main>;
}
