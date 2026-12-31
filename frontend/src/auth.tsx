import { createContext, useContext, useState, type ReactNode } from "react";

import { clearSavedFieldQueue } from "./lib/fieldOfflineQueue";
import type { RoleCode } from "./roles";

interface AuthState {
  role: RoleCode | null;
  userId: string | null;
  login: (role: RoleCode, userId?: string | null) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

// Dang nhap gia lap: chi chon vai tro. Thay bang phien that khi lam UC 07.02.
export function AuthProvider({ children, initialRole = null, initialUserId = null }: {
  children: ReactNode;
  initialRole?: RoleCode | null;
  initialUserId?: string | null;
}) {
  const [role, setRole] = useState<RoleCode | null>(initialRole);
  const [userId, setUserId] = useState<string | null>(initialUserId);
  function login(nextRole: RoleCode, nextUserId: string | null = null) {
    if (userId !== nextUserId) clearSavedFieldQueue();
    setRole(nextRole);
    setUserId(nextUserId);
  }
  function logout() {
    clearSavedFieldQueue();
    setRole(null);
    setUserId(null);
  }
  return (
    <AuthContext.Provider value={{ role, userId, login, logout }}>{children}</AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth ngoai AuthProvider");
  return ctx;
}
