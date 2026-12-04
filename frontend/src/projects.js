import { api } from "./api.js";

export const DOMAINS = [
  ["FINANCE", "Finance / Accounting"], ["LEGAL", "Legal"], ["IT", "IT / Digital"],
  ["HR", "Human resources"], ["MARKETING", "Marketing / Sales"],
  ["INDUSTRY", "Industry / Production"], ["MANAGEMENT", "Management / Strategy"], ["OTHER", "Other"],
];
export const createProject = (data) => api("projects/", { method: "POST", body: data });
export const updateProject = (id, data) => api(`projects/${id}/`, { method: "PATCH", body: data });
export const submitProject = (id) => api(`projects/${id}/submit/`, { method: "POST" });
export const cancelProject = (id) => api(`projects/${id}/cancel/`, { method: "POST" });
export const deleteProject = (id) => api(`projects/${id}/`, { method: "DELETE" });
export const uploadAttachment = (id, file) => {
  const body = new FormData();
  body.append("file", file);
  return api(`projects/${id}/attachments/`, { method: "POST", body });
};
export const removeAttachment = (id, attachmentId) => api(`projects/${id}/attachments/${attachmentId}/`, { method: "DELETE" });
export const downloadAttachment = (id, attachmentId) => api(`projects/${id}/attachments/${attachmentId}/download/`, { responseType: "blob" });
