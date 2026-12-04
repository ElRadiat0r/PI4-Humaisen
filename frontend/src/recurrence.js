import { api } from "./api.js";

export const saveRule = (id, body) => api(id ? `availability-rules/${id}/` : "availability-rules/", { method: id ? "PATCH" : "POST", body });
export const removeRule = (id) => api(`availability-rules/${id}/`, { method: "DELETE" });
export const generateRule = (id) => api(`availability-rules/${id}/generate/`, { method: "POST" });
export const addException = (id, body) => api(`availability-rules/${id}/exceptions/`, { method: "POST", body });
export const removeException = (id, exceptionId) => api(`availability-rules/${id}/exceptions/${exceptionId}/`, { method: "DELETE" });
