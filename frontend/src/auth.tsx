import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { api, SESSION_EXPIRED_EVENT } from "./api";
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
  session: AuthSession | null;
  login: (credential: string) => Promise<void>;
  mockLogin: (role: RoleCode, userId: string) => void;
  setSiteId: (siteId: string) => void;
  logout: () => Promise<void>;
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

export function AuthProvider({ children, initialRole = null, initialUserId = null }: {
  children: ReactNode;
  initialRole?: RoleCode | null;
  initialUserId?: string | null;
}) {
  const [session, setSession] = useState<AuthSession | null>(() => readAuthSession());
  const [role, setRole] = useState<RoleCode | null>(initialRole);
  const [userId, setUserId] = useState<string | null>(initialUserId);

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
  }

  function mockLogin(nextRole: RoleCode, nextUserId: string) {
    const savedUserId = getSavedFieldQueueUserId();
    if (savedUserId !== nextUserId) clearFieldQueue();
    clearAuthSession();
    setSession(null);
    setRole(nextRole);
    setUserId(nextUserId);
  }

  function setSiteId(siteId: string) {
    if (!session || !session.site_ids.includes(siteId)) return;
    const next = { ...session, site_id: siteId };
    saveAuthSession(next);
    setSession(next);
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
    }
  }

  useEffect(() => {
    const handleSessionExpired = () => {
      clearAuthSession();
      clearFieldQueue();
      setSession(null);
      setRole(null);
      setUserId(null);
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);

  return (
    <AuthContext.Provider value={{ role, userId, session, login, mockLogin, setSiteId, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth ngoài AuthProvider");
  return ctx;
}
