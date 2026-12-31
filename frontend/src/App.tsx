import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { useAuth } from "./auth";
import { MODULES } from "./modules";
import Login from "./pages/Login";
import ModulePage from "./pages/ModulePage";
import Inventory from "./pages/Inventory";
import Resources from "./pages/Resources";
import Operations from "./pages/Operations";
import Field from "./pages/Field";
import { ROLE_MODULES } from "./roles";

export default function App() {
  const { role, userId, logout } = useAuth();
  if (!role) return <Login />;
  const visible = MODULES.filter((m) => ROLE_MODULES[role].includes(m.code));
  return (
    <div className="app-shell">
      <nav className="app-nav" aria-label="Phân hệ">
        <p>Vai trò: {role}</p>
        <ul>
          {visible.map((m) => (
            <li key={m.code}>
              <NavLink to={m.path}>
                {m.code} {m.name}
              </NavLink>
            </li>
          ))}
        </ul>
        <button onClick={logout}>Đăng xuất</button>
      </nav>
      <div className="app-content">
        <Routes>
          {visible.map((m) => {
            const page = m.code === "06" ? <Inventory />
              : m.code === "02" ? <Resources />
                : m.code === "03" ? <Operations />
                  : m.code === "04" ? <Field />
                    : <ModulePage module={m} />;
            return <Route key={`${m.code}:${userId ?? "anonymous"}`} path={m.path} element={page} />;
          })}
          <Route path="*" element={<Navigate to={visible[0].path} replace />} />
        </Routes>
      </div>
    </div>
  );
}
