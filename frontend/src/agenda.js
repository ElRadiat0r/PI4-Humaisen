import { api } from "./api.js";

export const bookAppointment = (data) => api("appointments/", { method: "POST", body: data });
export const bookImmediateAppointment = ({ project_id, expert_id, slot, required_skills, min_level }) => api("appointments/immediate/", {
  method: "POST", body: { project_id, expert_id, slot, required_skills, min_level },
});
export const cancelAppointment = (id, reason) => api(`appointments/${id}/cancel/`, { method: "POST", body: { reason } });
export const rescheduleAppointment = (id, slot_id, window = {}) => api(`appointments/${id}/reschedule/`, { method: "POST", body: { slot_id, ...window } });
export const transitionConsultation = (id, action) => api(`consultations/${id}/${action}/`, { method: "POST" });
export const matchExperts = (data) => api("matching/", { method: "POST", body: data });
export function matchingCriteria(requiredSkills, minLevel = 1) {
  const level = Number(minLevel);
  if (!Number.isInteger(level) || level < 1 || level > 3) throw new Error("Choose a minimum level between 1 and 3.");
  return { required_skills: requiredSkills, min_level: level };
}
export const createAvailability = (data) => api("availability/", { method: "POST", body: data });
export const updateAvailability = (id, data) => api(`availability/${id}/`, { method: "PATCH", body: data });
export const availabilityAction = (id, action) => api(`availability/${id}/${action}/`, { method: "POST" });
export const deleteAvailability = (id) => api(`availability/${id}/`, { method: "DELETE" });

export function bookableMatchingSlots(match, slots, startsAt, endsAt) {
  const allowed = new Set(Array.isArray(match.slot_ids) ? match.slot_ids : []);
  return slots.filter((slot) => allowed.has(slot.id) && slot.expert_id === match.expert_id && slot.is_available
    && new Date(slot.starts_at) <= new Date(startsAt) && new Date(slot.ends_at) >= new Date(endsAt));
}
