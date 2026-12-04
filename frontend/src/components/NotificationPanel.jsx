import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiList } from "../api";
import { loadNotifications, readNotification } from "../notifications";
import { startVisiblePolling } from "../visiblePolling";
import { formatTime } from "../time";

export default function NotificationPanel() {
  const [notifications, setNotifications] = useState(null);
  const [error, setError] = useState("");
  const [pendingId, setPendingId] = useState(null);
  useEffect(() => {
    let active = true;
    const stop = startVisiblePolling(async () => {
      try {
        const data = await loadNotifications();
        if (active) {
          setNotifications((current) => apiList(data).map((notification) => ({
            ...notification,
            read_at: notification.read_at || current?.find((item) => item.id === notification.id)?.read_at || null,
          })));
          setError("");
        }
      } catch (failure) { if (active) setError(failure.message); }
    });
    return () => { active = false; stop(); };
  }, []);
  async function markRead(id) {
    setPendingId(id); setError("");
    try {
      const read = await readNotification(id);
      setNotifications((current) => current.map((item) => item.id === id ? read : item));
    } catch (failure) { setError(failure.message); }
    finally { setPendingId(null); }
  }
  const unread = notifications?.filter((item) => !item.read_at).length || 0;
  return <details style={{ maxWidth: 520 }}>
    <summary>Reminders ({unread})</summary>
    <section aria-label="Appointment reminders" style={{ border: "1px solid #ccc", padding: 12 }}>
      <p>Reminders are shown while you use the app. No e-mail or notification is sent when it is closed.</p>
      {error && <p role="alert">{error}</p>}
      {!notifications && !error && <p role="status">Loading reminders…</p>}
      {notifications?.length === 0 && <p>No reminder right now.</p>}
      <ul>{notifications?.map((notification) => <li key={notification.id} style={{ margin: "12px 0" }}>
        <p>{notification.message}</p><p>{formatTime(notification.starts_at)} · {notification.lead_minutes === 60 ? "1 hour" : "24 hours"} reminder</p>
        <Link to="/appointments">View appointment</Link>{" "}
        {notification.read_at ? <span>Read</span> : <button disabled={pendingId !== null} onClick={() => markRead(notification.id)}>Mark as read</button>}
      </li>)}</ul>
    </section>
  </details>;
}
