import { Link } from "react-router-dom";
import useResource from "../useResource";
import { apiList } from "../api";

export default function ClientDashboard() {
  const { data, error, reload } = useResource("projects/");
  return <main style={{ maxWidth: 720, margin: "24px auto" }}>
    <h1>My Dossiers</h1>
    <Link to="/client/new">+ New Dossier Projet</Link>
    {error && <p role="alert">{error} <button onClick={reload}>Try again</button></p>}
    {!data && !error && <p role="status">Loading dossiers…</p>}
    {data && apiList(data).length === 0 && <p>You have no dossier yet.</p>}
    <ul style={{ listStyle: "none", padding: 0 }}>
      {apiList(data).map((project) => <li key={project.id} style={{ border: "1px solid #ccc", padding: 12, margin: "12px 0" }}>
        <h2><Link to={`/client/projects/${project.id}`}>{project.title}</Link></h2>
        <p>Domain: {project.domain} · Status: {project.status_label || project.status}</p>
      </li>)}
    </ul>
  </main>;
}
