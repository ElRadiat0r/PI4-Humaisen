import { createContext, useContext, useEffect, useState } from "react";
import { getCurrentUser, verifySession } from "../auth";

const SessionContext = createContext({ user: null, pending: true, error: "" });

export function SessionProvider({ children }) {
  const [user, setUser] = useState(getCurrentUser);
  const [pending, setPending] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    const changed = () => setUser(getCurrentUser());
    window.addEventListener("humaisen-session", changed);
    window.addEventListener("storage", changed);
    verifySession().then((current) => {
      if (active) setUser(current);
    }).catch((failure) => {
      if (active) setError(failure.message);
    }).finally(() => {
      if (active) setPending(false);
    });
    return () => {
      active = false;
      window.removeEventListener("humaisen-session", changed);
      window.removeEventListener("storage", changed);
    };
  }, []);
  return <SessionContext.Provider value={{ user, pending, error }}>{children}</SessionContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export const useSession = () => useContext(SessionContext);
