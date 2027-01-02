import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";

import App from "./App";
import { AuthProvider } from "./auth";
import { MODULES } from "./modules";
import { ROLES, ROLE_MODULES, type RoleCode } from "./roles";

function renderAs(role: RoleCode | null, path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider initialRole={role}>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.sessionStorage.clear();
});
beforeEach(() => {
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    value: { removeItem: vi.fn(), getItem: vi.fn(() => null), setItem: vi.fn() },
  });
});

test("có 7 phân hệ và 10 vai trò", () => {
  expect(MODULES).toHaveLength(7);
  expect(ROLES).toHaveLength(10);
});

test("chưa đăng nhập thì thấy form xác thực thật", () => {
  renderAs(null);
  expect(screen.getByLabelText("Thông tin xác thực")).toHaveAttribute("type", "password");
});

test("đăng nhập thật lưu phiên rồi hiện menu phân hệ", async () => {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => String(input).endsWith("/auth/login")
    ? ({ ok: true, status: 200, json: async () => ({
      token: "opaque-test-token", expires_at: "2099-01-01T00:00:00Z", site_ids: ["site-a"],
    }) } as Response) : String(input).endsWith("/auth/me")
      ? ({ ok: true, status: 200, json: async () => ({ user_id: "ql-user", site_id: "site-a", roles: ["QL"],
        permissions: ["01.approve_schedule", "05.approve_obligation"], scoped_permissions: [], site_ids: ["site-a"] }) } as Response)
    : ({ ok: true, status: 200, json: async () => [], text: async () => "" } as Response)));
  renderAs(null);
  await userEvent.type(screen.getByLabelText("Thông tin xác thực"), "dev-ql-secret");
  await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
  expect(await screen.findByRole("link", { name: /06 Vật tư/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /01 Dịch vụ vệ sinh/ })).toBeInTheDocument();
  expect(await screen.findByText("Người dùng: ql-user · Vai trò: QL")).toBeInTheDocument();
  expect(window.sessionStorage.getItem("vclean.auth-session")).toContain("opaque-test-token");
});

test("tài khoản có nhiều cơ sở phải chọn cơ sở trước khi mở phân hệ", async () => {
  const meSites: string[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => String(input).endsWith("/auth/login")
    ? ({ ok: true, status: 200, json: async () => ({
      token: "multi-site-token", expires_at: "2099-01-01T00:00:00Z", site_ids: ["site-a", "site-b"],
    }) } as Response)
    : String(input).endsWith("/auth/me")
      ? (() => {
        const siteId = new Headers(init?.headers).get("X-Site-Id") ?? "";
        meSites.push(siteId);
        const role = siteId === "site-a" ? "QL" : "TK";
        return { ok: true, status: 200, json: async () => ({ user_id: "multi-user", site_id: siteId, roles: [role],
          permissions: [role === "QL" ? "01.approve_schedule" : "06.post_ledger"], scoped_permissions: [], site_ids: ["site-a", "site-b"] }) } as Response;
      })()
    : ({ ok: true, status: 200, json: async () => [], text: async () => "" } as Response)));
  renderAs(null);
  await userEvent.type(screen.getByLabelText("Thông tin xác thực"), "valid-credential");
  await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
  expect(await screen.findByRole("heading", { name: "Chọn cơ sở làm việc" })).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Cơ sở"), "site-a");
  expect(await screen.findByRole("link", { name: /01 Dịch vụ vệ sinh/ })).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Cơ sở"), "site-b");
  expect(await screen.findByRole("link", { name: /06 Vật tư/ })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: /01 Dịch vụ vệ sinh/ })).not.toBeInTheDocument();
  expect(JSON.parse(window.sessionStorage.getItem("vclean.auth-session") ?? "{}")).toMatchObject({ site_id: "site-b" });
  expect(meSites).toEqual(["site-a", "site-b"]);
});

test("login 503 explains that server authentication is not configured", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({
    ok: false, status: 503, text: async () => JSON.stringify({ detail: "login unavailable" }),
  }) as Response));
  renderAs(null);
  await userEvent.type(screen.getByLabelText("Thông tin xác thực"), "credential");
  await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("đăng nhập chưa được cấu hình");
});

test.each(ROLES.map((r) => r.code))("vai trò %s chỉ thấy phân hệ được phép", async (role) => {
  if (role === "TK") {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => [], text: async () => "" }) as Response));
  }
  renderAs(role);
  for (const m of MODULES) {
    const link = screen.queryByRole("link", { name: new RegExp(`^${m.code} `) });
    if (ROLE_MODULES[role].includes(m.code)) expect(link).toBeInTheDocument();
    else expect(link).not.toBeInTheDocument();
  }
  if (role === "TK") await screen.findByText("Chưa có số dư kho để hiển thị.");
});

test("HT vào thẳng /resources bị chuyển sang phân hệ được phép", () => {
  renderAs("HT", "/resources");
  expect(screen.queryByRole("link", { name: /^02 / })).not.toBeInTheDocument();
  expect(screen.getByRole("heading", { name: /03\./ })).toBeInTheDocument();
});
