import { useState } from "react";
import useResource from "../useResource";
import { apiList } from "../api";
import { saveProfile, LEVELS } from "../experts";
import AvailabilityEditor from "../components/AvailabilityEditor";

function ProfileForm({ profile, skills, saved }) {
  const [form, setForm] = useState({ bio: profile.bio, former_profession: profile.former_profession, years_experience: profile.years_experience, level: profile.level, timezone: profile.timezone, is_active: profile.is_active, skills: profile.skills.map((item) => ({ skill: item.skill.id, level: item.level })) });
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const change = (key, value) => setForm((current) => ({ ...current, [key]: value }));
  async function submit(event) {
    event.preventDefault(); setPending(true); setError(""); setMessage("");
    try { await saveProfile(form); setMessage("Profile saved."); saved(); }
    catch (failure) { setError(failure.message); }
    finally { setPending(false); }
  }
  function toggleSkill(id, checked) {
    change("skills", checked ? [...form.skills, { skill: id, level: 1 }] : form.skills.filter((item) => item.skill !== id));
  }
  return <form onSubmit={submit} style={{ display: "grid", gap: 12 }}>
    <label>Former profession<input value={form.former_profession} onChange={(e) => change("former_profession", e.target.value)} maxLength={150} /></label>
    <label>Biography<textarea rows={4} value={form.bio} onChange={(e) => change("bio", e.target.value)} /></label>
    <label>Years of experience<input type="number" min="0" max="70" value={form.years_experience} onChange={(e) => change("years_experience", Number(e.target.value))} required /></label>
    <label>Level<select value={form.level} onChange={(e) => change("level", Number(e.target.value))}>{LEVELS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
    <label>Timezone<input value={form.timezone} onChange={(e) => change("timezone", e.target.value)} placeholder="Europe/Paris" required /></label>
    <label><input type="checkbox" checked={form.is_active} onChange={(e) => change("is_active", e.target.checked)} /> Active profile</label>
    <fieldset><legend>Skills</legend>
      {skills.length === 0 && <p>No skill is available yet. An administrator can add skills.</p>}
      {skills.map((skill) => {
        const selected = form.skills.find((item) => item.skill === skill.id);
        return <div key={skill.id} style={{ margin: "8px 0" }}>
          <label><input type="checkbox" checked={Boolean(selected)} onChange={(e) => toggleSkill(skill.id, e.target.checked)} /> {skill.name}</label>{" "}
          {selected && <select aria-label={`${skill.name} level`} value={selected.level} onChange={(e) => change("skills", form.skills.map((item) => item.skill === skill.id ? { ...item, level: Number(e.target.value) } : item))}>{LEVELS.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select>}
        </div>;
      })}
    </fieldset>
    <button disabled={pending}>{pending ? "Saving…" : "Save profile"}</button>
    {error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}
  </form>;
}

export default function HumaiDashboard() {
  const profile = useResource("experts/me/");
  const skills = useResource("skills/");
  return <main style={{ maxWidth: 760, margin: "24px auto" }}>
    <h1>My HumAI space</h1>
    {(profile.error || skills.error) && <p role="alert">{profile.error || skills.error}</p>}
    {!profile.data && !profile.error && <p role="status">Loading profile…</p>}
    {profile.data && <>
      <p>Verification status: <strong>{profile.data.verification_status}</strong></p>
      {profile.data.rejection_reason && <p>Reason: {profile.data.rejection_reason}</p>}
      <h2>Profile</h2>
      {skills.data && <ProfileForm key={JSON.stringify(profile.data)} profile={profile.data} skills={apiList(skills.data)} saved={profile.reload} />}
      <AvailabilityEditor profile={profile.data} />
    </>}
  </main>;
}
