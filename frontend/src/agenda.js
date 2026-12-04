import { api } from "./api.js";

export const bookAppointment = (data) => api("appointments/", { method: "POST", body: data });
export const cancelAppointment = (id, reason) => api(`appointments/${id}/cancel/`, { method: "POST", body: { reason } });
export const rescheduleAppointment = (id, slot_id) => api(`appointments/${id}/reschedule/`, { method: "POST", body: { slot_id } });
export const transitionConsultation = (id, action) => api(`consultations/${id}/${action}/`, { method: "POST" });
export const matchExperts = (data) => api("matching/", { method: "POST", body: data });
export const createAvailability = (data) => api("availability/", { method: "POST", body: data });
export const updateAvailability = (id, data) => api(`availability/${id}/`, { method: "PATCH", body: data });
export const availabilityAction = (id, action) => api(`availability/${id}/${action}/`, { method: "POST" });
export const deleteAvailability = (id) => api(`availability/${id}/`, { method: "DELETE" });
