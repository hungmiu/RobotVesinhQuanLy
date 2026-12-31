import { createContext, useContext, useState, type ReactNode } from "react";

import type { RoleCode } from "./roles";

interface AuthState {
  role: RoleCode | null;
  login: (role: RoleCode) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

// Dang nhap gia lap: chi chon vai tro. Thay bang phien that khi lam UC 07.02.
export function AuthProvider({ children, initialRole = null }: { children: ReactNode; initialRole?: RoleCode | null }) {
  const [role, setRole] = useState<RoleCode | null>(initialRole);
  return (
    <AuthContext.Provider value={{ role, login: setRole, logout: () => setRole(null) }}>{children}</AuthContext.Provider>
  );
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth ngoai AuthProvider");
  return ctx;
}
