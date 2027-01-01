import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";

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

afterEach(() => vi.unstubAllGlobals());

test("có 7 phân hệ và 10 vai trò", () => {
  expect(MODULES).toHaveLength(7);
  expect(ROLES).toHaveLength(10);
});

test("chưa đăng nhập thì thấy màn chọn vai trò", () => {
  renderAs(null);
  expect(screen.getByLabelText("Vai trò")).toBeInTheDocument();
});

test("chọn vai trò hiện menu", async () => {
  renderAs(null);
  await userEvent.selectOptions(screen.getByLabelText("Vai trò"), "TK");
  Object.defineProperty(window, "localStorage", { configurable: true, value: { removeItem: vi.fn() } });
  await userEvent.click(screen.getByRole("button"));
  expect(screen.getByRole("link", { name: /06 Vật tư/ })).toBeInTheDocument();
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
