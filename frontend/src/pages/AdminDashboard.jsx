import { useState } from "react";
import { Link } from "react-router-dom";
import useResource from "../useResource";
import { apiList } from "../api";
import { verifyExpert, rejectExpert, createSkill } from "../experts";

export default function AdminDashboard() {
  const experts = useResource("experts/");
  const projects = useResource("projects/");
  const skills = useResource("skills/");
  const [reasons, setReasons] = useState({});
  const [newSkill, setNewSkill] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  async function action(run) {
    setPending(true); setError("");
    try { await run(); experts.reload(); projects.reload(); skills.reload(); }
    catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  const cell = { border: "1px solid #ccc", padding: 8, textAlign: "left" };
  return <main style={{ maxWidth: 960, margin: "24px auto" }}>
    <h1>Admin</h1>
    {(error || experts.error || projects.error || skills.error) && <p role="alert">{error || experts.error || projects.error || skills.error}</p>}
    <h2>HumAI experts</h2>
    {!experts.data && !experts.error && <p role="status">Loading experts…</p>}
    {experts.data && apiList(experts.data).length === 0 && <p>No expert profile yet.</p>}
    <div className="table-wrap"><table style={{ borderCollapse: "collapse", width: "100%" }}>
      <thead><tr>{["Expert", "Level", "Skills", "Status", "Action"].map((name) => <th style={cell} key={name}>{name}</th>)}</tr></thead>
      <tbody>{apiList(experts.data).map((expert) => <tr key={expert.id}>
        <td style={cell}>{expert.display_name}</td><td style={cell}>{expert.level_label}</td>
        <td style={cell}>{expert.skills.map((item) => item.skill.name).join(", ") || "None"}</td>
        <td style={cell}>{expert.verification_status}</td>
        <td style={cell}>
          <button disabled={pending || expert.verification_status === "VERIFIED"} onClick={() => action(() => verifyExpert(expert.id))}>Verify</button>{" "}
          <input aria-label={`Refusal reason for ${expert.display_name}`} placeholder="Refusal reason" value={reasons[expert.id] || ""} onChange={(e) => setReasons((current) => ({ ...current, [expert.id]: e.target.value }))} />{" "}
          <button disabled={pending || expert.verification_status === "REJECTED" || !reasons[expert.id]?.trim()} onClick={() => action(() => rejectExpert(expert.id, reasons[expert.id]))}>Reject</button>
        </td>
      </tr>)}</tbody>
    </table></div>
    <h2>Skills</h2>
    <p>{apiList(skills.data).map((skill) => skill.name).join(", ") || "No skill yet."}</p>
    <form onSubmit={(event) => { event.preventDefault(); action(async () => { await createSkill({ name: newSkill.trim() }); setNewSkill(""); }); }}>
      <label>Skill name<input value={newSkill} onChange={(e) => setNewSkill(e.target.value)} required maxLength={100} /></label>{" "}
      <button disabled={pending || !newSkill.trim()}>Add skill</button>
    </form>
    <h2>All dossiers</h2>
    {!projects.data && !projects.error && <p role="status">Loading dossiers…</p>}
    {projects.data && apiList(projects.data).length === 0 && <p>No dossier yet.</p>}
    <div className="table-wrap"><table style={{ borderCollapse: "collapse", width: "100%" }}>
      <thead><tr>{["Title", "Client ID", "Domain", "Status", "Created"].map((name) => <th style={cell} key={name}>{name}</th>)}</tr></thead>
      <tbody>{apiList(projects.data).map((project) => <tr key={project.id}>
        <td style={cell}><Link to={`/projects/${project.id}`}>{project.title}</Link></td><td style={cell}>{project.owner}</td><td style={cell}>{project.domain}</td>
        <td style={cell}>{project.status_label || project.status}</td><td style={cell}>{new Date(project.created_at).toLocaleString()}</td>
      </tr>)}</tbody>
    </table></div>
  </main>;
}
