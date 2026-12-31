import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { useAuth } from "./auth";
import { MODULES } from "./modules";
import Login from "./pages/Login";
import ModulePage from "./pages/ModulePage";
import Inventory from "./pages/Inventory";
import Resources from "./pages/Resources";
import Operations from "./pages/Operations";
import { ROLE_MODULES } from "./roles";

export default function App() {
  const { role, logout } = useAuth();
  if (!role) return <Login />;
  const visible = MODULES.filter((m) => ROLE_MODULES[role].includes(m.code));
  return (
    <div style={{ display: "flex" }}>
      <nav aria-label="Phân hệ">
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
      <div>
        <Routes>
          {visible.map((m) => (
            <Route key={m.code} path={m.path} element={m.code === "06" ? <Inventory /> : m.code === "02" ? <Resources /> : m.code === "03" ? <Operations /> : <ModulePage module={m} />} />
          ))}
          <Route path="*" element={<Navigate to={visible[0].path} replace />} />
        </Routes>
      </div>
    </div>
  );
}
