import { BrowserRouter, Routes, Route, Link, useNavigate, useLocation } from "react-router-dom";
import Login from "./pages/Login";
import Register from "./pages/Register";
import ClientDashboard from "./pages/ClientDashboard";
import HumaiDashboard from "./pages/HumaiDashboard";
import AdminDashboard from "./pages/AdminDashboard";
import NotFound from "./pages/NotFound";
import NewProject from "./pages/NewProject";
import ProjectDetail from "./pages/ProjectDetail";
import Appointments from "./pages/Appointments";
import AgendaHistory from "./pages/AgendaHistory";
import ProtectedRoute from "./components/ProtectedRoute";
import { logout, homeForRole } from "./auth";
import { SessionProvider, useSession } from "./components/SessionProvider";
import { useState } from "react";
import NotificationPanel from "./components/NotificationPanel";

function Nav() {
  useLocation(); //
  const navigate = useNavigate();
  const { user, error } = useSession();
  const [logoutError, setLogoutError] = useState("");

  async function handleLogout() {
    try { await logout(); }
    catch (failure) { setLogoutError(`Signed out on this device. ${failure.message}`); }
    finally { navigate("/login"); }
  }

  return (
    <nav style={{ display: "flex", gap: 12, padding: 12, alignItems: "center" }}>
      {error && <span role="alert">{error}</span>}
      {logoutError && <span role="alert">{logoutError}</span>}
      {!user && (
        <>
          <Link to="/login">Login</Link>
          <Link to="/register">Register</Link>
        </>
      )}
      {user && (
        <>
          <span>{user.email} ({user.role})</span>
          <Link to={homeForRole[user.role]}>My space</Link>
          <Link to="/appointments">Appointments</Link>
          <Link to="/history">History</Link>
          <NotificationPanel key={user.id} />
          <button onClick={handleLogout}>Logout</button>
        </>
      )}
    </nav>
  );
}

function PageRoutes() {
  const { user } = useSession();
  return <Routes key={`${user?.id || "anonymous"}-${user?.role || "none"}`}>
    <Route path="/" element={<Login />} />
    <Route path="/login" element={<Login />} />
    <Route path="/register" element={<Register />} />
    <Route path="/client" element={<ProtectedRoute role="client"><ClientDashboard /></ProtectedRoute>} />
    <Route path="/client/new" element={<ProtectedRoute role="client"><NewProject /></ProtectedRoute>} />
    <Route path="/client/projects/:id" element={<ProtectedRoute role="client"><ProjectDetail /></ProtectedRoute>} />
    <Route path="/projects/:id" element={<ProtectedRoute><ProjectDetail /></ProtectedRoute>} />
    <Route path="/appointments" element={<ProtectedRoute><Appointments /></ProtectedRoute>} />
    <Route path="/history" element={<ProtectedRoute><AgendaHistory /></ProtectedRoute>} />
    <Route path="/humai" element={<ProtectedRoute role="humai"><HumaiDashboard /></ProtectedRoute>} />
    <Route path="/admin" element={<ProtectedRoute role="admin"><AdminDashboard /></ProtectedRoute>} />
    <Route path="*" element={<NotFound />} />
  </Routes>;
}

export default function App() {
  return (
    <SessionProvider><BrowserRouter>
      <Nav />
      <PageRoutes />
    </BrowserRouter></SessionProvider>
  );
}
