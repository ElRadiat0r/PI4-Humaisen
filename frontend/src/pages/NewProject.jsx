import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { createProject, uploadAttachment, DOMAINS } from "../projects";

export default function NewProject() {
  const navigate = useNavigate();
  const [form, setForm] = useState({ title: "", description: "", domain: "OTHER", consent_data_processing: false, consent_ai_analysis: false });
  const [files, setFiles] = useState([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [savedId, setSavedId] = useState(null);
  const change = (key, value) => setForm((current) => ({ ...current, [key]: value }));
  async function save(event) {
    event.preventDefault();
    if (pending || savedId) return;
    setPending(true); setError("");
    try {
      const project = await createProject(form);
      setSavedId(project.id);
      for (const file of files) await uploadAttachment(project.id, file);
      navigate(`/client/projects/${project.id}`);
    } catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  return <main style={{ maxWidth: 640, margin: "24px auto" }}>
    <h1>New Dossier Projet</h1>
    <form onSubmit={save} style={{ display: "grid", gap: 12 }}>
      <label>Title<input value={form.title} onChange={(e) => change("title", e.target.value)} required maxLength={200} /></label>
      <label>Problem description<textarea rows={6} value={form.description} onChange={(e) => change("description", e.target.value)} required /></label>
      <label>Domain<select value={form.domain} onChange={(e) => change("domain", e.target.value)}>{DOMAINS.map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select></label>
      <label>Attachments (optional, 10 MB per file)<input type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.txt,.csv,.docx,.xlsx" onChange={(e) => setFiles(Array.from(e.target.files))} /></label>
      <label><input type="checkbox" checked={form.consent_data_processing} onChange={(e) => change("consent_data_processing", e.target.checked)} /> I consent to the processing of my dossier.</label>
      <label><input type="checkbox" checked={form.consent_ai_analysis} onChange={(e) => change("consent_ai_analysis", e.target.checked)} disabled={!form.consent_data_processing} /> I consent to AI-assisted analysis (optional).</label>
      <button disabled={pending || Boolean(savedId)}>{pending ? "Saving…" : "Save draft"}</button>
      {error && <p role="alert">{error}</p>}
      {savedId && <p>Your draft was saved. <Link to={`/client/projects/${savedId}`}>Open it to review or retry attachments.</Link></p>}
    </form>
  </main>;
}
