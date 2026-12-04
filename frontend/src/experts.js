import { api } from "./api.js";

export const LEVELS = [[1, "Confirmed"], [2, "Senior"], [3, "Expert"]];
export const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const saveProfile = (data) => api("experts/me/", { method: "PATCH", body: data });
export const verifyExpert = (id) => api(`experts/${id}/verify/`, { method: "POST" });
export const rejectExpert = (id, reason) => api(`experts/${id}/reject/`, { method: "POST", body: { reason } });
export const createSkill = (data) => api("skills/", { method: "POST", body: data });
