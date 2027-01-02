import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { api, apiErrorMessage, PERMISSIONS_STALE_EVENT, SESSION_EXPIRED_EVENT } from "./api";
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
  scopedPermissions: ScopedPermission[];
  authError: string;
  can: (permission: string, resource?: PermissionResource) => boolean;
  refreshMe: () => Promise<void>;
  session: AuthSession | null;
  login: (credential: string) => Promise<void>;
  mockLogin: (role: RoleCode, userId: string) => void;
  setSiteId: (siteId: string) => void;
  logout: () => Promise<void>;
}

export type ResourceKind = "contract" | "zone" | "floor" | "robot" | "warehouse";
export interface PermissionResource { kind: ResourceKind; id: string }
export interface ScopedPermission {
  permission: string;
  scope_kind: ResourceKind;
  scope_id: string;
}

interface AuthMe {
  user_id: string;
  site_id: string;
  roles: string[];
  permissions: string[];
  scoped_permissions: ScopedPermission[];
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

export function AuthProvider({ children, initialRole = null, initialUserId = null, initialPermissions = [], initialScopedPermissions = [] }: {
  children: ReactNode;
  initialRole?: RoleCode | null;
  initialUserId?: string | null;
  initialPermissions?: string[];
  initialScopedPermissions?: ScopedPermission[];
}) {
  const [session, setSession] = useState<AuthSession | null>(() => readAuthSession());
  const [role, setRole] = useState<RoleCode | null>(initialRole);
  const [userId, setUserId] = useState<string | null>(initialUserId);
  const [roles, setRoles] = useState<string[]>(initialRole ? [initialRole] : []);
  const [permissions, setPermissions] = useState<string[]>(initialPermissions);
  const [scopedPermissions, setScopedPermissions] = useState<ScopedPermission[]>(initialScopedPermissions);
  const [authError, setAuthError] = useState("");
  const meRequestId = useRef(0);

  async function refreshMe() {
    const requestId = ++meRequestId.current;
    const current = readAuthSession();
    if (!current?.site_id) return;
    setAuthError("");
    try {
      const user = await api<AuthMe>("/auth/me");
      const latest = readAuthSession();
      if (requestId !== meRequestId.current || !latest || latest.token !== current.token || latest.site_id !== current.site_id) return;
      const validScoped = Array.isArray(user.scoped_permissions) && user.scoped_permissions.every((value) =>
        value && typeof value.permission === "string"
        && ["contract", "zone", "floor", "robot", "warehouse"].includes(value.scope_kind)
        && typeof value.scope_id === "string");
      if (typeof user.user_id !== "string" || user.site_id !== current.site_id
          || !Array.isArray(user.roles) || !user.roles.every((value) => typeof value === "string")
          || !Array.isArray(user.permissions) || !user.permissions.every((value) => typeof value === "string")
          || !validScoped
          || !Array.isArray(user.site_ids) || !user.site_ids.every((value) => typeof value === "string")) {
        throw new Error("Máy chủ trả về danh tính hoặc quyền không hợp lệ.");
      }
      const nextRoles = [...new Set(user.roles)];
      const roleCodes: RoleCode[] = ["VH", "VS", "QL", "GS", "KH", "HD", "KT", "TK", "QT", "HT"];
      const siteIds = [...new Set(user.site_ids)];
      const selectedSite = current.site_id && siteIds.includes(current.site_id)
        ? current.site_id : siteIds.length === 1 ? siteIds[0] : null;
      const nextSession: AuthSession = { ...latest, site_ids: siteIds, site_id: selectedSite };
      saveAuthSession(nextSession);
      setSession(nextSession);
      if (selectedSite !== current.site_id) {
        setUserId(null);
        setRoles([]);
        setRole(null);
        setPermissions([]);
        setScopedPermissions([]);
        return;
      }
      setUserId(user.user_id);
      setRoles(nextRoles);
      setRole(roleCodes.find((code) => nextRoles.includes(code)) ?? null);
      const nextPermissions = [...new Set(user.permissions)];
      setPermissions(nextPermissions);
      setScopedPermissions([...new Map(user.scoped_permissions
        .filter((value) => !nextPermissions.includes(value.permission))
        .map((value) => [`${value.permission}:${value.scope_kind}:${value.scope_id}`, value])).values()]);
    } catch (error) {
      const latest = readAuthSession();
      if (requestId !== meRequestId.current || !latest || latest.token !== current.token || latest.site_id !== current.site_id) return;
      setUserId(null);
      setRoles([]);
      setRole(null);
      setPermissions([]);
      setScopedPermissions([]);
      setAuthError(apiErrorMessage(error, "Không thể tải quyền từ máy chủ. Vui lòng thử lại."));
    }
  }

  function can(permission: string, resource?: PermissionResource): boolean {
    if (permissions.includes(permission)) return true;
    return scopedPermissions.some((grant) => grant.permission === permission
      && (!resource || (grant.scope_kind === resource.kind && grant.scope_id === resource.id)));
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
    meRequestId.current += 1;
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
    setScopedPermissions([]);
    setAuthError("");
  }

  function mockLogin(nextRole: RoleCode, nextUserId: string) {
    meRequestId.current += 1;
    const savedUserId = getSavedFieldQueueUserId();
    if (savedUserId !== nextUserId) clearFieldQueue();
    clearAuthSession();
    setSession(null);
    setRole(nextRole);
    setUserId(nextUserId);
    setRoles([nextRole]);
    setPermissions([]);
    setScopedPermissions([]);
    setAuthError("");
  }

  function setSiteId(siteId: string) {
    if (!session || !session.site_ids.includes(siteId)) return;
    meRequestId.current += 1;
    const next = { ...session, site_id: siteId };
    saveAuthSession(next);
    setSession(next);
    setRole(null);
    setUserId(null);
    setRoles([]);
    setPermissions([]);
    setScopedPermissions([]);
    setAuthError("");
  }

  async function logout() {
    meRequestId.current += 1;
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
      setScopedPermissions([]);
      setAuthError("");
    }
  }

  useEffect(() => {
    const refresh = () => {
      void refreshMe();
    };
    const activeSession = readAuthSession();
    if (activeSession?.site_id && !initialRole) refresh();
    window.addEventListener(PERMISSIONS_STALE_EVENT, refresh);
    return () => {
      meRequestId.current += 1;
      window.removeEventListener(PERMISSIONS_STALE_EVENT, refresh);
    };
  }, [initialRole, session?.token, session?.site_id]);

  useEffect(() => {
    const handleSessionExpired = () => {
      meRequestId.current += 1;
      clearAuthSession();
      clearFieldQueue();
      setSession(null);
      setRole(null);
      setUserId(null);
      setRoles([]);
      setPermissions([]);
      setScopedPermissions([]);
      setAuthError("");
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);

  return (
    <AuthContext.Provider value={{ role, userId, roles, permissions, scopedPermissions, authError, can, refreshMe,
      session, login, mockLogin, setSiteId, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth ngoài AuthProvider");
  return ctx;
}
