import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { useAuth } from "./auth";
import { MODULES } from "./modules";
import { ROLE_MODULES } from "./roles";
import Login from "./pages/Login";
import ModulePage from "./pages/ModulePage";
import Inventory from "./pages/Inventory";
import Resources from "./pages/Resources";
import Operations from "./pages/Operations";
import Field from "./pages/Field";
import Cleaning from "./pages/Cleaning";
import Contracts from "./pages/Contracts";
import GrantAdmin from "./pages/GrantAdmin";

export default function App() {
  const { role, roles, permissions, scopedPermissions, userId, session, setSiteId, logout, authError, refreshMe } = useAuth();
  if (!session && !role) return <Login />;

  const visible = role || roles.length || permissions.length || scopedPermissions.length
    ? MODULES.filter((module) => roles.some((value) => ROLE_MODULES[value as keyof typeof ROLE_MODULES]?.includes(module.code))
      || permissions.some((permission) => permission.startsWith(`${module.code}.`))
      || scopedPermissions.some(({ permission }) => permission.startsWith(`${module.code}.`)))
    : [];
  if (session && session.site_ids.length > 1 && !session.site_id) {
    return (
      <main className="site-picker">
        <h1>Chọn cơ sở làm việc</h1>
        <label>
          Cơ sở
          <select aria-label="Cơ sở" defaultValue="" onChange={(event) => setSiteId(event.target.value)}>
            <option value="" disabled>Chọn cơ sở</option>
            {session.site_ids.map((siteId) => <option key={siteId} value={siteId}>{siteId}</option>)}
          </select>
        </label>
        <button onClick={() => void logout().catch(() => undefined)}>Đăng xuất</button>
      </main>
    );
  }
  if (authError) {
    return <main className="business-page" aria-labelledby="auth-refresh-title">
      <h1 id="auth-refresh-title">Không thể tải quyền</h1>
      <p role="alert">{authError}</p>
      <button type="button" onClick={() => void refreshMe()}>Thử lại</button>
    </main>;
  }

  return (
    <div className="app-shell">
      <nav className="app-nav" aria-label="Phân hệ">
        {session && <label className="site-switcher">
          Cơ sở
          <select aria-label="Cơ sở" value={session.site_id ?? ""} onChange={(event) => setSiteId(event.target.value)}>
            {session.site_ids.map((siteId) => <option key={siteId} value={siteId}>{siteId}</option>)}
          </select>
        </label>}
        {userId && (session
          ? <p>Người dùng: {userId} · Vai trò: {roles.join(", ") || role}</p>
          : <p>Vai trò giả lập: {role}</p>)}
        <ul>
          {visible.map((module) => (
            <li key={module.code}>
              <NavLink to={module.path}>{module.code} {module.name}</NavLink>
            </li>
          ))}
        </ul>
        <button onClick={() => void logout().catch(() => undefined)}>Đăng xuất</button>
      </nav>
      <div className="app-content">
        <Routes>
          {visible.map((module) => {
            const page = module.code === "02" ? <Resources />
                : module.code === "03" ? <Operations />
                  : module.code === "04" ? <Field />
                    : module.code === "06" ? <Inventory />
                      : module.code === "01" ? <Cleaning />
                        : module.code === "05" ? <Contracts />
                        : module.code === "07" ? <GrantAdmin />
                      : <ModulePage module={module} />;
            return <Route key={`${module.code}:${userId ?? session?.site_id ?? "anonymous"}`} path={module.path} element={page} />;
          })}
          <Route path="*" element={visible[0] ? <Navigate to={visible[0].path} replace /> : <p>Không có phân hệ phù hợp với quyền hiện tại.</p>} />
        </Routes>
      </div>
    </div>
  );
}
