import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";

import App from "../App";
import { AuthProvider } from "../auth";

const makerId = "10000000-0000-4000-8000-000000000001";
const beneficiaryId = "10000000-0000-4000-8000-000000000002";
const resourceId = "10000000-0000-4000-8000-000000000003";
const grantId = "10000000-0000-4000-8000-000000000004";
const grant = {
  id: grantId, site_id: "site-a", user_id: beneficiaryId, role: "VS", state: "pending", policy_ver: 1,
  valid_from: "2027-01-02T00:00:00Z", valid_to: null, scopes: [{ kind: "site", id: null }],
  explicit_permissions: [], denied_permissions: [], maker_id: makerId, decision: "pending", reviewer_id: null, reason: null,
};
type TestGrant = Omit<typeof grant, "state" | "decision" | "reviewer_id" | "reason"> & {
  state: string; decision: string; reviewer_id: string | null; reason: string | null;
};

function response(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body, text: async () => JSON.stringify(body) } as Response;
}

function saveSession() {
  window.sessionStorage.setItem("vclean.auth-session", JSON.stringify({ token: "grant-test-token",
    expires_at: "2099-01-01T00:00:00Z", site_ids: ["site-a"], site_id: "site-a" }));
}

function renderPage(userId = makerId, permissions = ["07.manage_grants"]) {
  return render(<MemoryRouter initialEntries={["/admin"]}><AuthProvider initialRole="QT" initialUserId={userId}
    initialPermissions={permissions}><App /></AuthProvider></MemoryRouter>);
}

function successApi() {
  let current: TestGrant = { ...grant };
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input); calls.push({ url, init });
    const method = init?.method ?? "GET";
    if (url.endsWith("/admin/grants") && method === "POST") {
      current = { ...current, ...JSON.parse(String(init?.body)), id: grantId, maker_id: makerId, state: "pending", decision: "pending" };
      return response(current, 201);
    }
    if (url.endsWith(`/admin/grants/${grantId}/decision`)) {
      const body = JSON.parse(String(init?.body));
      current = { ...current, state: body.decision === "approved" ? "approved" : "rejected", decision: body.decision,
        reviewer_id: "reviewer-id", reason: body.reason };
      return response(current);
    }
    if (url.endsWith(`/admin/grants/${grantId}/apply`)) {
      current = { ...current, state: "active" };
      return response(current);
    }
    if (url.endsWith(`/admin/grants/${grantId}/revoke`)) {
      current = { ...current, state: "revoked" };
      return response(current);
    }
    if (url.endsWith(`/admin/grants/${grantId}`)) return response(current);
    if (url.startsWith("/api/admin/grants")) return response([current]);
    return response([]);
  }));
  return calls;
}

beforeEach(() => { window.sessionStorage.clear(); saveSession(); });
afterEach(() => { vi.unstubAllGlobals(); window.sessionStorage.clear(); });

test("lists and filters grants, creates a scoped request, and loads its detail", async () => {
  const calls = successApi();
  renderPage();
  expect(await screen.findByText(grantId)).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Lọc theo mã người dùng"), beneficiaryId);
  await userEvent.selectOptions(screen.getByLabelText("Trạng thái"), "pending");
  await userEvent.click(screen.getByRole("button", { name: "Lọc" }));
  await waitFor(() => expect(calls.some((call) => call.url.includes(`user_id=${beneficiaryId}`) && call.url.includes("state=pending"))).toBe(true));

  const form = screen.getByRole("region", { name: "Lập yêu cầu grant" });
  await userEvent.type(within(form).getByLabelText("Mã người hưởng"), beneficiaryId);
  await userEvent.selectOptions(within(form).getByLabelText("Loại phạm vi"), "warehouse");
  await userEvent.type(within(form).getByLabelText("Mã tài nguyên"), resourceId);
  await userEvent.click(within(form).getByLabelText("05.approve_obligation"));
  expect(within(form).queryByRole("checkbox", { name: "07.approve_grant" })).not.toBeInTheDocument();
  await userEvent.click(within(form).getByRole("button", { name: "Gửi yêu cầu" }));
  expect(await screen.findByRole("status")).toHaveTextContent("grant chưa có hiệu lực");
  const create = calls.find((call) => call.url.endsWith("/admin/grants") && call.init?.method === "POST");
  expect(JSON.parse(String(create?.init?.body))).toMatchObject({
    user_id: beneficiaryId, role: "VS", scopes: [{ kind: "warehouse", id: resourceId }],
    explicit_permissions: ["05.approve_obligation"], denied_permissions: [],
  });
  expect(new Headers(create?.init?.headers).get("X-Site-Id")).toBe("site-a");

  await userEvent.click(screen.getByRole("button", { name: grantId }));
  expect(await screen.findByRole("heading", { name: `Grant ${grantId}` })).toBeInTheDocument();
  expect(await screen.findByText(/Phạm vi: warehouse:/)).toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith(`/admin/grants/${grantId}`))).toBe(true);
});

test("runs the three grant lifecycle steps with independent roles", async () => {
  const calls = successApi();
  renderPage("reviewer-id", ["07.manage_grants", "07.approve_grant"]);
  await screen.findByText(grantId);
  await userEvent.click(screen.getByRole("button", { name: grantId }));
  await screen.findByRole("heading", { name: `Grant ${grantId}` });
  await userEvent.click(screen.getByRole("button", { name: "Duyệt grant" }));
  expect(await screen.findByText(/grant chờ QT áp dụng/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Áp dụng grant" }));
  expect(await screen.findByText("Đã áp dụng grant.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Thu hồi grant" }));
  expect(await screen.findByText("Đã thu hồi grant.")).toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith(`/admin/grants/${grantId}/decision`))).toBe(true);
  expect(calls.some((call) => call.url.endsWith(`/admin/grants/${grantId}/apply`))).toBe(true);
  expect(calls.some((call) => call.url.endsWith(`/admin/grants/${grantId}/revoke`))).toBe(true);
});

test.each([
  [makerId, "không phải người lập"],
  [beneficiaryId, "không phải người hưởng"],
])("hides the PD decision action for the %s account", async (userId) => {
  successApi();
  renderPage(userId, ["07.approve_grant"]);
  await screen.findByText(grantId);
  await userEvent.click(screen.getByRole("button", { name: grantId }));
  await screen.findByRole("heading", { name: `Grant ${grantId}` });
  expect(screen.queryByRole("button", { name: "Duyệt grant" })).not.toBeInTheDocument();
});

test("hides apply for the beneficiary even when the account can manage grants", async () => {
  const current = { ...grant, state: "approved", decision: "approved" };
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input); calls.push({ url, init });
    if (url.endsWith(`/admin/grants/${grantId}`)) return response(current);
    if (url.startsWith("/api/admin/grants")) return response([current]);
    return response([]);
  }));
  renderPage(beneficiaryId, ["07.manage_grants"]);
  await screen.findByText(grantId);
  await userEvent.click(screen.getByRole("button", { name: grantId }));
  await screen.findByRole("heading", { name: `Grant ${grantId}` });
  expect(screen.queryByRole("button", { name: "Áp dụng grant" })).not.toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith(`/admin/grants/${grantId}/apply`))).toBe(false);
});

test("shows the server refusal for an ungrantable 07.approve_grant permission", async () => {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input).endsWith("/admin/grants") && init?.method === "POST") {
      return response({ detail: "07.approve_grant không cấp qua API; cấp qua quy trình khởi tạo" }, 422);
    }
    if (String(input).startsWith("/api/admin/grants")) return response([]);
    return response([]);
  }));
  renderPage();
  await screen.findByText("Không có grant phù hợp.");
  const form = screen.getByRole("region", { name: "Lập yêu cầu grant" });
  expect(within(form).queryByRole("checkbox", { name: "07.approve_grant" })).not.toBeInTheDocument();
  await userEvent.type(within(form).getByLabelText("Mã người hưởng"), beneficiaryId);
  await userEvent.click(within(form).getByRole("button", { name: "Gửi yêu cầu" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("07.approve_grant không cấp qua API");
});

test("shows the server refusal for the mutually exclusive 05 grant pair", async () => {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (String(input).endsWith("/admin/grants") && init?.method === "POST") {
      return response({ detail: "Không thể cấp đồng thời 05.approve_obligation và 05.confirm_provider tại cùng cơ sở" }, 422);
    }
    if (String(input).startsWith("/api/admin/grants")) return response([]);
    return response([]);
  }));
  renderPage();
  await screen.findByText("Không có grant phù hợp.");
  const form = screen.getByRole("region", { name: "Lập yêu cầu grant" });
  await userEvent.type(within(form).getByLabelText("Mã người hưởng"), beneficiaryId);
  await userEvent.click(within(form).getByLabelText("05.approve_obligation"));
  await userEvent.click(within(form).getByLabelText("05.confirm_provider"));
  await userEvent.click(within(form).getByRole("button", { name: "Gửi yêu cầu" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Không thể cấp đồng thời 05.approve_obligation và 05.confirm_provider");
});

test("keeps Vietnamese 403 and 409 server messages visible for decisions and apply", async () => {
  let current = { ...grant };
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.endsWith("/auth/me")) return response({ user_id: "reviewer-id", site_id: "site-a", roles: ["QT"],
      permissions: ["07.manage_grants", "07.approve_grant"], scoped_permissions: [], site_ids: ["site-a"] });
    if (url.endsWith("/decision")) return response({ detail: "PD không có thẩm quyền cho yêu cầu này" }, 403);
    if (url.endsWith("/apply")) return response({ detail: "grant đã đổi trạng thái; tải lại trước khi áp dụng" }, 409);
    if (url.endsWith(`/admin/grants/${grantId}`)) return response(current);
    if (url.startsWith("/api/admin/grants")) return response([current]);
    return response([]);
  }));
  renderPage("reviewer-id", ["07.manage_grants", "07.approve_grant"]);
  await screen.findByText(grantId);
  await userEvent.click(screen.getByRole("button", { name: grantId }));
  await screen.findByRole("button", { name: "Duyệt grant" });
  await userEvent.click(screen.getByRole("button", { name: "Duyệt grant" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("PD không có thẩm quyền cho yêu cầu này");
  current = { ...current, state: "approved", decision: "approved" };
  await userEvent.click(screen.getByRole("button", { name: grantId }));
  await userEvent.click(await screen.findByRole("button", { name: "Áp dụng grant" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("grant đã đổi trạng thái; tải lại trước khi áp dụng");
});
