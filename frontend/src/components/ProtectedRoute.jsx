import { Navigate } from "react-router-dom";
import { homeForRole } from "../auth";
import { useSession } from "./SessionProvider";

export default function ProtectedRoute({ role, children }) {
  const { user, pending } = useSession();
  if (pending) return <p role="status">Checking your session…</p>;
  if (!user) return <Navigate to="/login" replace />;
  if (role && user.role !== role) return <Navigate to={homeForRole[user.role]} replace />;
  return children;
}
