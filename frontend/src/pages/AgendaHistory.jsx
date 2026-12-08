import { Link, useLocation, useNavigate } from "react-router-dom";
import useResource from "../useResource";
import { apiList } from "../api";
import { useSession } from "../components/SessionProvider";
import { formatTime } from "../time";
import { historyObjects, historyLabels, historyPath, visibleHistoryMetadata, historyValue } from "../history";

export default function AgendaHistory() {
  const { user } = useSession();
  const location = useLocation();
  const navigate = useNavigate();
  const query = new URLSearchParams(location.search);
  const appointmentId = query.get("appointment_id");
  const objectId = query.get("object_id");
  const objectType = query.get("object_type") || "";
  const history = useResource(historyPath({ appointment_id: appointmentId, object_type: objectType }));
  const events = apiList(history.data).filter((event) => !objectId || String(event.object_id) === objectId);
  const objectOptions = user.role === "client" ? historyObjects.filter(([type]) => ["appointment", "consultation"].includes(type)) : historyObjects;
  function filterType(value) {
    const updated = new URLSearchParams(location.search);
    updated.delete("object_id");
    if (value) updated.set("object_type", value); else updated.delete("object_type");
    navigate(`/history${updated.size ? `?${updated}` : ""}`);
  }
  return <main style={{ maxWidth: 850, margin: "24px auto" }}>
    <h1>{user.role === "client" ? "Your appointment history" : user.role === "humai" ? "Your agenda history" : "Agenda history"}</h1>
    <label>Event type<select value={objectType} onChange={(event) => filterType(event.target.value)}>
      <option value="">All recorded activity</option>
      {objectOptions.map(([type, name]) => <option key={type} value={type}>{name}</option>)}
    </select></label>{" "}<button onClick={history.reload}>Refresh history</button>
    {(appointmentId || objectId) && <p>Viewing {appointmentId ? `appointment #${appointmentId}` : `${historyObjects.find(([type]) => type === objectType)?.[1] || "object"} #${objectId}`}. <Link to="/history">View all your recorded activity</Link></p>}
    {history.error && <p role="alert">{history.error}</p>}
    {!history.data && !history.error && <p role="status">Loading history…</p>}
    {history.data && events.length === 0 && <p>No recorded event matches this view.</p>}
    <ol style={{ paddingLeft: 24 }}>{events.map((event) => <li key={event.id} style={{ borderBottom: "1px solid #ccc", padding: "12px 0" }}>
      <h2 style={{ fontSize: "1.1rem" }}>{event.action.replaceAll(".", " · ").replaceAll("_", " ")}</h2>
      <p>{formatTime(event.created_at)} · {event.actor_id ? `Account #${event.actor_id}` : "Account unavailable"}</p>
      <p>{historyObjects.find(([type]) => type === event.object_type)?.[1] || event.object_type} #{event.object_id}
        {event.appointment_id && <> · <Link to={`/history?appointment_id=${event.appointment_id}`}>Appointment #{event.appointment_id}</Link></>}
      </p>
      {visibleHistoryMetadata(event.metadata).length > 0 && <dl>
        {visibleHistoryMetadata(event.metadata).map(([key, value]) => <div key={key} style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          <dt><strong>{historyLabels[key]}:</strong></dt>
          <dd style={{ margin: 0 }}>{["starts_at", "ends_at"].includes(key) ? formatTime(value) : historyValue(value)}</dd>
        </div>)}
      </dl>}
    </li>)}</ol>
  </main>;
}
