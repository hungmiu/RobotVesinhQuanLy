import { useState } from "react";

import { useAuth } from "../auth";
import { ROLES, type RoleCode } from "../roles";

const mockUserIds: Record<RoleCode, string> = {
  VH: "00000000-0000-4000-8000-000000000001",
  VS: "00000000-0000-4000-8000-000000000002",
  QL: "00000000-0000-4000-8000-000000000003",
  GS: "00000000-0000-4000-8000-000000000004",
  KH: "00000000-0000-4000-8000-000000000005",
  HD: "00000000-0000-4000-8000-000000000006",
  KT: "00000000-0000-4000-8000-000000000007",
  TK: "00000000-0000-4000-8000-000000000008",
  QT: "00000000-0000-4000-8000-000000000009",
  HT: "00000000-0000-4000-8000-000000000010",
};

export default function Login() {
  const { login } = useAuth();
  const [role, setRole] = useState<RoleCode | "">("");
  const [userId, setUserId] = useState("");
  return (
    <main>
      <h1>Đăng nhập (giả lập)</h1>
      <label>
        Vai trò
        <select value={role} onChange={(event) => {
          const selected = event.target.value as RoleCode | "";
          setRole(selected);
          setUserId(selected ? mockUserIds[selected] : "");
        }}>
          <option value="" disabled>
            Chọn vai trò
          </option>
          {ROLES.map((r) => (
            <option key={r.code} value={r.code}>
              {r.code} - {r.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Mã tài khoản
        <input value={userId} onChange={(event) => setUserId(event.target.value)} />
      </label>
      <button disabled={!role || !userId.trim()} onClick={() => role && login(role, userId.trim())}>
        Đăng nhập
      </button>
    </main>
  );
}
