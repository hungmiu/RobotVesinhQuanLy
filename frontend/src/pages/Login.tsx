import { useAuth } from "../auth";
import { ROLES, type RoleCode } from "../roles";

export default function Login() {
  const { login } = useAuth();
  return (
    <main>
      <h1>Đăng nhập (giả lập)</h1>
      <label>
        Vai trò
        <select defaultValue="" onChange={(e) => e.target.value && login(e.target.value as RoleCode)}>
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
    </main>
  );
}
