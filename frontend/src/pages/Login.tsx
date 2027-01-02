import { useState, type FormEvent } from "react";

import { ApiError } from "../api";
import { useAuth } from "../auth";
import { ROLES, type RoleCode } from "../roles";

const MOCK_LOGIN_ENABLED = import.meta.env.VITE_MOCK_LOGIN === "1";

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
  const { login, mockLogin } = useAuth();
  const [credential, setCredential] = useState("");
  const [role, setRole] = useState<RoleCode | "">("");
  const [userId, setUserId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (MOCK_LOGIN_ENABLED) {
        if (!role || !userId.trim()) return;
        mockLogin(role, userId.trim());
      } else {
        await login(credential.trim());
      }
    } catch (err) {
      setError(err instanceof ApiError && err.status === 503
        ? "đăng nhập chưa được cấu hình"
        : err instanceof Error ? err.message : "Không thể đăng nhập. Vui lòng thử lại.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-page" aria-labelledby="login-title">
      <h1 id="login-title">Đăng nhập V-CLEAN</h1>
      <p>Phiên đăng nhập được cấp và kiểm tra bởi máy chủ.</p>
      <form onSubmit={(event) => void submit(event)}>
        {MOCK_LOGIN_ENABLED ? <>
          <p role="note">Đang bật đăng nhập giả lập theo cấu hình phát triển.</p>
          <label>
            Vai trò
            <select value={role} onChange={(event) => {
              const selected = event.target.value as RoleCode | "";
              setRole(selected);
              setUserId(selected ? mockUserIds[selected] : "");
            }} required>
              <option value="" disabled>Chọn vai trò</option>
              {ROLES.map((item) => <option key={item.code} value={item.code}>{item.code} - {item.name}</option>)}
            </select>
          </label>
          <label>
            Mã tài khoản giả lập
            <input value={userId} onChange={(event) => setUserId(event.target.value)} required />
          </label>
        </> : <label>
          Thông tin xác thực
          <input
            type="password"
            autoComplete="current-password"
            value={credential}
            onChange={(event) => setCredential(event.target.value)}
            required
          />
        </label>}
        {error && <p role="alert">{error}</p>}
        <button type="submit" disabled={busy || (MOCK_LOGIN_ENABLED ? !role || !userId.trim() : !credential.trim())}>
          {busy ? "Đang đăng nhập…" : "Đăng nhập"}
        </button>
      </form>
    </main>
  );
}
