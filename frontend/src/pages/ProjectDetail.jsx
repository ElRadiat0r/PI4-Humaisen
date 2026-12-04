import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { getCurrentUser, homeForRole } from "../auth";
import useResource from "../useResource";
import { apiList } from "../api";
import { DOMAINS, updateProject, submitProject, cancelProject, uploadAttachment, removeAttachment, downloadAttachment } from "../projects";
import MatchingBooking from "../components/MatchingBooking";

export default function ProjectDetail() {
  const { id } = useParams();
  const user = getCurrentUser();
  const projectResource = useResource(`projects/${id}/`);
  const attachmentResource = useResource(`projects/${id}/attachments/`);
  const project = projectResource.data;
  const [form, setForm] = useState(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  useEffect(() => {
    if (project) Promise.resolve().then(() => setForm({ title: project.title, description: project.description, domain: project.domain, consent_data_processing: project.consent_data_processing, consent_ai_analysis: project.consent_ai_analysis }));
  }, [project]);
  const own = project?.owner === user?.id;
  const edit = own && project?.status === "DRAFT";
  const change = (key, value) => setForm((current) => ({ ...current, [key]: value }));
  async function action(run) {
    setPending(true); setError("");
    try { await run(); projectResource.reload(); attachmentResource.reload(); }
    catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  async function download(attachment) {
    await action(async () => {
      const blob = await downloadAttachment(id, attachment.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url; anchor.download = attachment.original_name;
      anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }
  return <main style={{ maxWidth: 760, margin: "24px auto" }}>
    <Link to={homeForRole[user?.role] || "/login"}>← My space</Link>
    {projectResource.error && <p role="alert">{projectResource.error}</p>}
    {!project && !projectResource.error && <p role="status">Loading dossier…</p>}
    {project && <>
      <h1>{project.title}</h1><p>Status: <strong>{project.status_label || project.status}</strong></p>
      {error && <p role="alert">{error}</p>}
      {edit && form ? <form onSubmit={(event) => { event.preventDefault(); action(() => updateProject(id, form)); }} style={{ display: "grid", gap: 12 }}>
        <label>Title<input value={form.title} onChange={(e) => change("title", e.target.value)} required /></label>
        <label>Description<textarea rows={6} value={form.description} onChange={(e) => change("description", e.target.value)} required /></label>
        <label>Domain<select value={form.domain} onChange={(e) => change("domain", e.target.value)}>{DOMAINS.map(([code, name]) => <option key={code} value={code}>{name}</option>)}</select></label>
        <label><input type="checkbox" checked={form.consent_data_processing} onChange={(e) => change("consent_data_processing", e.target.checked)} /> Data processing consent</label>
        <label><input type="checkbox" checked={form.consent_ai_analysis} onChange={(e) => change("consent_ai_analysis", e.target.checked)} /> AI analysis consent</label>
        <button disabled={pending}>Save changes</button>
        <button type="button" disabled={pending} onClick={() => action(async () => { await updateProject(id, form); await submitProject(id); })}>Submit dossier</button>
      </form> : <><p><strong>Domain:</strong> {project.domain}</p><p style={{ whiteSpace: "pre-wrap" }}>{project.description}</p>
        <p>Data processing consent: {project.consent_data_processing ? "Yes" : "No"} · AI analysis consent: {project.consent_ai_analysis ? "Yes" : "No"}</p></>}
      {own && ["DRAFT", "SUBMITTED", "MATCHED", "SCHEDULED", "IN_PROGRESS"].includes(project.status) && <button disabled={pending} onClick={() => action(() => cancelProject(id))}>Cancel dossier</button>}
      <h2>Attachments</h2>
      {attachmentResource.error && <p role="alert">{attachmentResource.error}</p>}
      {attachmentResource.data && apiList(attachmentResource.data).length === 0 && <p>No attachment.</p>}
      <ul>{apiList(attachmentResource.data).map((attachment) => <li key={attachment.id}>
        {attachment.original_name} ({Math.ceil(attachment.size / 1024)} KB){" "}
        <button disabled={pending} onClick={() => download(attachment)}>Download</button>{" "}
        {own && !["CLOSED", "CANCELLED"].includes(project.status) && <button disabled={pending} onClick={() => action(() => removeAttachment(id, attachment.id))}>Remove</button>}
      </li>)}</ul>
      {own && !["CLOSED", "CANCELLED"].includes(project.status) && <label>Add attachments<input type="file" multiple disabled={pending} onChange={(event) => {
        const files = Array.from(event.target.files); event.target.value = "";
        action(async () => { for (const file of files) await uploadAttachment(id, file); });
      }} /></label>}
      <p>Created: {new Date(project.created_at).toLocaleString()} · Updated: {new Date(project.updated_at).toLocaleString()}</p>
      {own && user?.role === "client" && project.status === "SUBMITTED" && <MatchingBooking projectId={id} booked={projectResource.reload} />}
      {["SCHEDULED", "IN_PROGRESS", "DELIVERED"].includes(project.status) && <p><Link to="/appointments">View appointments and consultations</Link></p>}
    </>}
  </main>;
}
