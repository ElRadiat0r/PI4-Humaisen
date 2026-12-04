const API_ROOT = (import.meta.env?.VITE_API_URL || "http://127.0.0.1:8000/api").replace(/\/$/, "");
const ACCESS_KEY = "humaisenAccess";
const REFRESH_KEY = "humaisenRefresh";

export const getAccessToken = () => localStorage.getItem(ACCESS_KEY);
export const saveTokens = ({ access, refresh }) => {
  localStorage.setItem(ACCESS_KEY, access);
  localStorage.setItem(REFRESH_KEY, refresh);
};
export const clearTokens = () => {
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem("currentUser");
  announceSession();
};

export const announceSession = () => {
  if (typeof window !== "undefined") window.dispatchEvent(new Event("humaisen-session"));
};

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

function errorMessage(data, fallback) {
  if (typeof data === "string") return data;
  if (data?.detail) return data.detail;
  if (data?.error) return data.error;
  if (data && typeof data === "object") {
    return Object.entries(data).map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(", ") : value}`).join(" · ");
  }
  return fallback;
}

async function send(path, options, accessToken) {
  const headers = new Headers(options.headers || {});
  const isForm = options.body instanceof FormData;
  let body = options.body;
  if (body !== undefined && body !== null && !isForm) {
    headers.set("Content-Type", "application/json");
    if (typeof body !== "string") body = JSON.stringify(body);
  }
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const { responseType, ...fetchOptions } = options;
  const response = await fetch(`${API_ROOT}/${path.replace(/^\//, "")}`, { ...fetchOptions, body, headers });
  if (response.ok && responseType === "blob") return { response, data: await response.blob() };
  const raw = await response.text();
  const data = raw ? (() => { try { return JSON.parse(raw); } catch { return raw; } })() : null;
  return { response, data };
}

let refreshInFlight = null;

async function refreshAccess() {
  if (!refreshInFlight) {
    const refresh = localStorage.getItem(REFRESH_KEY);
    refreshInFlight = (async () => {
      try {
        const result = await send("auth/token/refresh/", { method: "POST", body: { refresh } });
        // A logout or another login while this request was running wins.
        if (localStorage.getItem(REFRESH_KEY) !== refresh) return false;
        if (!result.response.ok || !result.data?.access) {
          clearTokens();
          return false;
        }
        saveTokens({ access: result.data.access, refresh: result.data.refresh || refresh });
        return true;
      } catch (error) {
        if (localStorage.getItem(REFRESH_KEY) === refresh) clearTokens();
        throw error;
      } finally {
        refreshInFlight = null;
      }
    })();
  }
  return refreshInFlight;
}

export async function api(path, options = {}, retry = true) {
  const sentAccess = getAccessToken();
  const { response, data } = await send(path, options, sentAccess);
  if (response.status === 401 && retry && localStorage.getItem(REFRESH_KEY)) {
    if (await refreshAccess()) {
      return api(path, options, false);
    }
  }
  if (!response.ok) {
    if (response.status === 401 && getAccessToken() === sentAccess && sentAccess) clearTokens();
    throw new ApiError(errorMessage(data, `Request failed (${response.status})`), response.status);
  }
  return data;
}

export const apiList = (data) => Array.isArray(data) ? data : (data?.results || []);
