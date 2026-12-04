import { api } from "./api.js";

export const loadNotifications = () => api("notifications/");
export const readNotification = (id) => api(`notifications/${id}/read/`, { method: "POST" });
