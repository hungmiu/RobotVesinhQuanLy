import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { SESSION_EXPIRED_EVENT } from "./api";
import { clearSavedFieldQueue, FieldOfflineQueue } from "./lib/fieldOfflineQueue";
import type { RoleCode } from "./roles";

interface AuthState {
  role: RoleCode | null;
  userId: string | null;
  login: (role: RoleCode, userId?: string | null) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

function getSavedFieldQueueUserId(): string | null {
  try {
    return new FieldOfflineQueue(window.localStorage).getSnapshot().package?.user_id ?? null;
  } catch {
    return null;
  }
}

// Dang nhap gia lap: chi chon vai tro. Thay bang phien that khi lam UC 07.02.
export function AuthProvider({ children, initialRole = null, initialUserId = null }: {
  children: ReactNode;
  initialRole?: RoleCode | null;
  initialUserId?: string | null;
}) {
  const [role, setRole] = useState<RoleCode | null>(initialRole);
  const [userId, setUserId] = useState<string | null>(initialUserId);
  function login(nextRole: RoleCode, nextUserId: string | null = null) {
    const savedUserId = getSavedFieldQueueUserId();
    if (!nextUserId || savedUserId !== nextUserId) clearSavedFieldQueue();
    setRole(nextRole);
    setUserId(nextUserId);
  }
  function logout() {
    clearSavedFieldQueue();
    setRole(null);
    setUserId(null);
  }
  useEffect(() => {
    const handleSessionExpired = () => {
      clearSavedFieldQueue();
      setRole(null);
      setUserId(null);
    };
    window.addEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, handleSessionExpired);
  }, []);
  return (
    <AuthContext.Provider value={{ role, userId, login, logout }}>{children}</AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth ngoai AuthProvider");
  return ctx;
}
