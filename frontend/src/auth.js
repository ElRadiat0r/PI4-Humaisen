import { api, announceSession, clearTokens, getAccessToken, saveTokens } from "./api.js";

const CURRENT_KEY = "currentUser";
export const homeForRole = { client: "/client", humai: "/humai", admin: "/admin" };

// Previous prototypes stored passwords in this key. It is never an identity source.
localStorage.removeItem("users");

function storeUser(user) {
  if (!homeForRole[user?.role]) throw new Error("The server returned an unknown account role.");
  localStorage.setItem(CURRENT_KEY, JSON.stringify(user));
  announceSession();
  return user;
}

export async function register(email, password, role) {
  await api("auth/register/", { method: "POST", body: { email, password, role } }, false);
}

export async function login(email, password) {
  const result = await api("auth/login/", { method: "POST", body: { email, password } }, false);
  saveTokens(result.tokens);
  return storeUser(result.user);
}

export async function verifySession() {
  const access = getAccessToken();
  if (!access) return null;
  const current = localStorage.getItem(CURRENT_KEY);
  try {
    const user = await api("auth/me/");
    if (localStorage.getItem(CURRENT_KEY) !== current) return getCurrentUser();
    return storeUser(user);
  } catch (error) {
    if ((error.status === 401 || error.status === 403) && localStorage.getItem(CURRENT_KEY) === current && getAccessToken() === access) clearTokens();
    throw error;
  }
}

export async function logout() {
  const refresh = localStorage.getItem("humaisenRefresh");
  try {
    if (refresh) await api("auth/logout/", { method: "POST", body: { refresh } }, false);
  } finally {
    clearTokens();
  }
}

export function getCurrentUser() {
  if (!getAccessToken()) return null;
  try {
    const user = JSON.parse(localStorage.getItem(CURRENT_KEY) || "null");
    return homeForRole[user?.role] ? user : null;
  } catch {
    return null;
  }
}
