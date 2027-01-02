import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { api, PERMISSIONS_STALE_EVENT, SESSION_EXPIRED_EVENT } from "./api";
import { clearSavedFieldQueue, FieldOfflineQueue } from "./lib/fieldOfflineQueue";
import { clearAuthSession, readAuthSession, saveAuthSession, type AuthSession } from "./session";
import type { RoleCode } from "./roles";

interface LoginResult {
  token: string;
  expires_at: string;
  site_ids: string[];
}

interface AuthState {
  role: RoleCode | null;
  userId: string | null;
  roles: string[];
  permissions: string[];
  session: AuthSession | null;
  login: (credential: string) => Promise<void>;
  mockLogin: (role: RoleCode, userId: string) => void;
  setSiteId: (siteId: string) => void;
  logout: () => Promise<void>;
}

interface AuthMe {
  user_id: string;
  site_id: string;
  roles: string[];
  permissions: string[];
  site_ids: string[];
}

const AuthContext = createContext<AuthState | null>(null);

function getSavedFieldQueueUserId(): string | null {
  try {
    return new FieldOfflineQueue(window.localStorage).getSnapshot().package?.user_id ?? null;
  } catch {
    return null;
  }
}

function clearFieldQueue(): void {
  try {
    clearSavedFieldQueue();
  } catch {
    // The browser may block localStorage; auth expiry still needs to end the session.
  }
}

export function AuthProvider({ children, initialRole = null, initialUserId = null, initialPermissions = [] }: {
  children: ReactNode;
  initialRole?: RoleCode | null;
  initialUserId?: string | null;
  initialPermissions?: string[];
}) {
  const [session, setSession] = useState<AuthSession | null>(() => readAuthSession());
  const [role, setRole] = useState<RoleCode | null>(initialRole);
  const [userId, setUserId] = useState<string | null>(initialUserId);
  const [roles, setRoles] = useState<string[]>(initialRole ? [initialRole] : []);
  const [permissions, setPermissions] = useState<string[]>(initialPermissions);

  async function refreshMe() {
    const current = readAuthSession();
    if (!current?.site_id) return;
    const user = await api<AuthMe>("/auth/me");
    const latest = readAuthSession();
    if (!latest || latest.token !== current.token || latest.site_id !== current.site_id) return;
    if (typeof user.user_id !== "string" || user.site_id !== current.site_id
        || !Array.isArray(user.roles) || !user.roles.every((value) => typeof value === "string")
        || !Array.isArray(user.permissions) || !user.permissions.every((value) => typeof value === "string")
        || !Array.isArray(user.site_ids) || !user.site_ids.every((value) => typeof value === "string")) {
      throw new Error("Máy chủ trả về danh tính hoặc quyền không hợp lệ.");
    }
    const nextRoles = [...new Set(user.roles)];
    const roleCodes: RoleCode[] = ["VH", "VS", "QL", "GS", "KH", "HD", "KT", "TK", "QT", "HT"];
    setUserId(user.user_id);
    setRoles(nextRoles);
    setRole(roleCodes.find((code) => nextRoles.includes(code)) ?? null);
    setPermissions([...new Set(user.permissions)]);
  }

  async function login(credential: string) {
    const result = await api<LoginResult>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ credential }),
    });
    if (typeof result.token !== "string" || !result.token || !Array.isArray(result.site_ids)
        || !result.site_ids.every((siteId) => typeof siteId === "string")) {
      throw new Error("Máy chủ trả về phiên đăng nhập không hợp lệ.");
    }
    if (!result.site_ids.length) throw new Error("Tài khoản chưa được cấp quyền tại cơ sở nào.");
    const next: AuthSession = {
      token: result.token,
      expires_at: result.expires_at,
      site_ids: result.site_ids,
      site_id: result.site_ids.length === 1 ? result.site_ids[0] : null,
    };
    saveAuthSession(next);
    clearFieldQueue();
    setSession(next);
    setRole(null);
    setUserId(null);
    setRoles([]);
    setPermissions([]);
  }

  function mockLogin(nextRole: RoleCode, nextUserId: string) {
    const savedUserId = getSavedFieldQueueUserId();
    if (savedUserId !== nextUserId) clearFieldQueue();
    clearAuthSession();
    setSession(null);
    setRole(nextRole);
    setUserId(nextUserId);
    setRoles([nextRole]);
    setPermissions([]);
  }

  function setSiteId(siteId: string) {
    if (!session || !session.site_ids.includes(siteId)) return;
    const next = { ...session, site_id: siteId };
    saveAuthSession(next);
    setSession(next);
    setRole(null);
    setUserId(null);
    setRoles([]);
    setPermissions([]);
  }

  async function logout() {
    try {
      if (session) await api<void>("/auth/logout", { method: "POST" });
    } finally {
      clearAuthSession();
      clearFieldQueue();
      setSession(null);
      setRole(null);
      setUserId(null);
      setRoles([]);
      setPermissions([]);
    }
  }

  useEffect(() => {
    let current = true;
    const refresh = () => {
      if (!current) return;
      void refreshMe().catch(() => undefined);
    };
    const activeSession = readAuthSession();
    if (activeSession?.site_id && !initialRole) refresh();
    window.addEventListener(PERMISSIONS_STALE_EVENT, refresh);
    return () => {
      current = false;
      window.removeEventListener(PERMISSIONS_STALE_EVENT, refresh);
    };
  }, [initialRole, session?.token, session?.site_id]);

  useEffect(() => {
    const handleSessionExpired = () => {
      clearAuthSession();
      clearFieldQueue();
      setSession(null);
      setRole(null);
      setUserId(null);
      setRoles([]);
      setPermissions([]);
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);

  return (
    <AuthContext.Provider value={{ role, userId, roles, permissions, session, login, mockLogin, setSiteId, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth ngoài AuthProvider");
  return ctx;
}
