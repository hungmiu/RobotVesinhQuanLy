import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";

import App from "../App";
import { AuthProvider } from "../auth";

const order = {
  id: "0f987c20-8bc6-4fd7-8c18-3c3079bfa212", zone_id: "2c1c91ef-dd5b-49fa-90a5-cc7f6696e349",
  source: "adhoc", state: "assigned", start_at: "2027-01-02T06:00:00Z", due_at: "2027-01-02T08:00:00Z",
  plan_id: null, assignees: ["9a02c1e4-3fc2-4f67-bf1e-1892159a5a11"], required_evidence: 1, pending_receiver: null, ver: 2,
};
const item = {
  id: "f94dcd45-1820-4a74-b4ca-b7c2c782ae32", order_id: order.id, mandatory: true,
  progress: 0.5, ver: 3, rework_open: false, evidence_count: 0,
};

function jsonResponse(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body, text: async () => JSON.stringify(body) } as Response;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function saveSession() {
  window.sessionStorage.setItem("vclean.auth-session", JSON.stringify({
    token: "cleaning-test-token", expires_at: "2099-01-01T00:00:00Z", site_ids: ["site-a"], site_id: "site-a",
  }));
}

function renderPage(userId = "cleaning-reviewer", permissions = ["01.approve_schedule"], scopedPermissions: { permission: string; scope_kind: "zone"; scope_id: string }[] = []) {
  return render(<MemoryRouter initialEntries={["/cleaning"]}><AuthProvider initialRole="QL" initialUserId={userId}
    initialPermissions={permissions} initialScopedPermissions={scopedPermissions}><App /></AuthProvider></MemoryRouter>);
}

function cleanApiFetch(options: { status?: number; detail?: string } = {}) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    if (url.endsWith("/cleaning/orders")) {
      if (options.status) return jsonResponse({ detail: options.detail ?? "Thao tác không được chấp nhận." }, options.status);
      return jsonResponse([order]);
    }
    if (url.endsWith("/cleaning/handover")) return jsonResponse({ pending: [order], notify_manager: [] });
    if (url.endsWith(`/cleaning/orders/${order.id}/progress`)) return jsonResponse({ order_id: order.id, progress: 0.5 });
    if (url.endsWith(`/cleaning/orders/${order.id}/items`)) return jsonResponse([item]);
    if (url.endsWith("/cleaning/complaints")) return jsonResponse({ ...order, id: "complaint-created", source: "complaint", state: "pending_verification" }, 201);
    return jsonResponse(order);
  }));
  return calls;
}

beforeEach(() => { window.sessionStorage.clear(); saveSession(); });
afterEach(() => { vi.unstubAllGlobals(); window.sessionStorage.clear(); });

test("loads orders and details through authenticated site-scoped API calls", async () => {
  const calls = cleanApiFetch();
  renderPage();

  expect(await screen.findByText(order.id)).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Chọn phiếu" }), order.id);
  expect(await screen.findByText("Tiến độ tổng: 50%")).toBeInTheDocument();
  expect(await screen.findByText(/Hạng mục/)).toBeInTheDocument();

  const listCall = calls.find((call) => call.url.endsWith("/cleaning/orders"));
  const headers = new Headers(listCall?.init?.headers);
  expect(headers.get("Authorization")).toBe("Bearer cleaning-test-token");
  expect(headers.get("X-Site-Id")).toBe("site-a");
  expect(headers.has("X-Role")).toBe(false);
});

test("filters and paginates the server-provided work-order list", async () => {
  const manyOrders = Array.from({ length: 11 }, (_, index) => ({
    ...order, id: `0f987c20-8bc6-4fd7-8c18-3c3079bfa2${String(index).padStart(2, "0")}`,
    state: index === 10 ? "closed" : "assigned",
  }));
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => String(input).endsWith("/cleaning/orders")
    ? jsonResponse(manyOrders)
    : jsonResponse({ pending: [], notify_manager: [] })));
  renderPage();
  expect(await screen.findByText("Trang 1/2 · 11 phiếu")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Sau" }));
  expect(screen.getByText("Trang 2/2 · 11 phiếu")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Trạng thái"), "closed");
  expect(screen.getByText("Trang 1/1 · 1 phiếu")).toBeInTheDocument();
});

test.each([
  [403, "Bạn không có quyền thực hiện thao tác này."],
  [409, "Quy tắc nghiệp vụ đã chặn thao tác."],
  [503, "cleaning service is not configured"],
])("shows API %s as a readable Vietnamese message", async (status, message) => {
  cleanApiFetch({ status, detail: message });
  renderPage();
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
});

test("a 401 clears the server session and returns to login", async () => {
  cleanApiFetch({ status: 401, detail: "Phiên hết hạn." });
  renderPage();
  expect(await screen.findByLabelText("Thông tin xác thực")).toBeInTheDocument();
  expect(window.sessionStorage.getItem("vclean.auth-session")).toBeNull();
});

test("rejects an empty evidence count with a field error before sending a work order", async () => {
  const calls = cleanApiFetch();
  renderPage();
  await screen.findByText(order.id);
  const evidenceInput = screen.getByLabelText("Số bằng chứng cần nộp");
  const form = evidenceInput.closest("form") as HTMLFormElement;
  await userEvent.type(within(form).getByLabelText("Mã khu vực"), order.zone_id);
  fireEvent.change(evidenceInput, { target: { value: "" } });
  fireEvent.submit(form);

  expect(await screen.findByRole("alert")).toHaveTextContent("Số bằng chứng cần nộp phải là số nguyên");
  expect(calls.some((call) => call.url.endsWith("/cleaning/orders") && call.init?.method === "POST")).toBe(false);
});

test("rejects empty area and duration with field errors before sending", async () => {
  const calls = cleanApiFetch();
  renderPage();
  await screen.findByText(order.id);

  const areaInput = screen.getByLabelText("Diện tích (m²)");
  const areaForm = areaInput.closest("form") as HTMLFormElement;
  fireEvent.change(screen.getAllByLabelText("Mã khu vực")[0], { target: { value: order.zone_id } });
  fireEvent.change(areaInput, { target: { value: "" } });
  fireEvent.submit(areaForm);
  expect(await screen.findByRole("alert")).toHaveTextContent("Diện tích phải là số ít nhất 0.01");

  const durationInput = screen.getByLabelText("Thời lượng (phút)");
  const durationForm = durationInput.closest("form") as HTMLFormElement;
  fireEvent.change(within(durationForm).getByLabelText("Mã khu vực"), { target: { value: order.zone_id } });
  fireEvent.change(durationInput, { target: { value: "" } });
  fireEvent.submit(durationForm);
  expect(await screen.findByText("Thời lượng phải là số nguyên từ 1 đến 1440.")).toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith("/cleaning/plans") && call.init?.method === "POST")).toBe(false);
  expect(calls.some((call) => call.url.includes("/cleaning/zones/") && call.init?.method === "POST")).toBe(false);
});

test("a slower earlier order detail does not replace the latest selection", async () => {
  const otherOrder = { ...order, id: "1f987c20-8bc6-4fd7-8c18-3c3079bfa212", state: "in_progress" };
  const earlierOrderResponse = deferred<Response>();
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/cleaning/orders")) return jsonResponse([order, otherOrder]);
    if (url.endsWith("/cleaning/handover")) return jsonResponse({});
    if (url.endsWith(`/cleaning/orders/${order.id}`)) return earlierOrderResponse.promise;
    if (url.endsWith(`/cleaning/orders/${otherOrder.id}`)) return jsonResponse(otherOrder);
    if (url.endsWith("/progress")) return jsonResponse({ order_id: otherOrder.id, progress: 0.75 });
    if (url.endsWith("/items")) return jsonResponse([{ ...item, order_id: otherOrder.id }]);
    return jsonResponse({});
  }));
  renderPage();
  await screen.findByText(order.id);
  const selector = screen.getByRole("combobox", { name: "Chọn phiếu" });
  await userEvent.selectOptions(selector, order.id);
  await userEvent.selectOptions(selector, otherOrder.id);
  expect(await screen.findByRole("heading", { name: `Phiếu ${otherOrder.id}` })).toBeInTheDocument();

  earlierOrderResponse.resolve(jsonResponse(order));
  await waitFor(() => expect(screen.getByRole("heading", { name: `Phiếu ${otherOrder.id}` })).toBeInTheDocument());
  expect(screen.queryByRole("heading", { name: `Phiếu ${order.id}` })).not.toBeInTheDocument();
});

test("submitting a customer complaint uses the exact endpoint and body", async () => {
  const calls = cleanApiFetch();
  renderPage();
  await screen.findByText(order.id);
  await userEvent.type(screen.getByLabelText("Mã khu vực cần phản ánh"), order.zone_id);
  await userEvent.click(screen.getByRole("button", { name: "Gửi phản ánh" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Đã gửi phản ánh");
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/cleaning/complaints"))).toBe(true));
  const complaintCall = calls.find((call) => call.url.endsWith("/cleaning/complaints"));
  expect(complaintCall?.init?.method).toBe("POST");
  expect(JSON.parse(String(complaintCall?.init?.body))).toEqual({ zone_id: order.zone_id });
  expect(new Headers(complaintCall?.init?.headers).get("Authorization")).toBe("Bearer cleaning-test-token");
  expect(JSON.stringify(complaintCall?.init?.headers)).not.toContain("X-Role");
});

test("creates, approves, and publishes a cleaning plan through the backend endpoints", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  const plan = {
    id: "22d96a6b-2d85-4879-a4e6-53caa61f7a19", zone_id: order.zone_id,
    owner_id: "owner-from-server", state: "draft", approver_id: null, first_day: "2027-01-02", last_day: "2027-01-09",
  };
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input); calls.push({ url, init });
    if (url.endsWith("/cleaning/orders")) return jsonResponse([]);
    if (url.endsWith("/cleaning/handover")) return jsonResponse({});
    if (url.endsWith("/cleaning/plans/" + plan.id + "/approve")) return jsonResponse({ ...plan, state: "approved", approver_id: "different-user" });
    if (url.endsWith("/cleaning/plans/" + plan.id + "/publish")) return jsonResponse({ created: 2, skipped: 0, conflicts: [] });
    if (url.endsWith("/cleaning/plans")) return jsonResponse(plan, 201);
    return jsonResponse({});
  }));
  renderPage("cleaning-reviewer", [], [{ permission: "01.approve_schedule", scope_kind: "zone", scope_id: order.zone_id }]);
  await screen.findByText("Không có phiếu phù hợp.");
  const planSection = screen.getByRole("region", { name: "Kế hoạch vệ sinh" });
  await userEvent.type(within(planSection).getByLabelText("Mã khu vực"), order.zone_id);
  await userEvent.click(within(planSection).getByRole("button", { name: "Tạo kế hoạch" }));
  expect(await screen.findByRole("heading", { name: `Kế hoạch ${plan.id}` })).toBeInTheDocument();
  await userEvent.click(within(planSection).getByRole("button", { name: "Duyệt kế hoạch" }));
  await userEvent.click(await within(planSection).findByRole("button", { name: "Công bố kế hoạch" }));
  expect(await screen.findByText(/Đã công bố: 2 phiếu/)).toBeInTheDocument();

  const createCall = calls.find((call) => call.url.endsWith("/cleaning/plans"));
  expect(createCall?.init?.method).toBe("POST");
  expect(JSON.parse(String(createCall?.init?.body))).toMatchObject({ zone_id: order.zone_id, freq: "daily", times: ["06:00:00"] });
  expect(new Headers(createCall?.init?.headers).get("Authorization")).toBe("Bearer cleaning-test-token");
  expect(calls.some((call) => call.url.endsWith(`/cleaning/plans/${plan.id}/approve`))).toBe(true);
  expect(calls.some((call) => call.url.endsWith(`/cleaning/plans/${plan.id}/publish`))).toBe(true);
});

test("hides plan approval and publish for its maker and without 01.approve_schedule", async () => {
  const plan = {
    id: "32d96a6b-2d85-4879-a4e6-53caa61f7a19", zone_id: order.zone_id,
    owner_id: "plan-maker", state: "draft", approver_id: null, first_day: "2027-01-02", last_day: "2027-01-09",
  };
  const renderCreatedPlan = async (userId: string, permissions: string[]) => {
    vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/cleaning/orders")) return jsonResponse([]);
      if (url.endsWith("/cleaning/handover")) return jsonResponse({});
      if (url.endsWith("/cleaning/plans")) return jsonResponse(plan, 201);
      return jsonResponse({});
    }));
    const page = renderPage(userId, permissions);
    await screen.findByText("Không có phiếu phù hợp.");
    const section = screen.getByRole("region", { name: "Kế hoạch vệ sinh" });
    await userEvent.type(within(section).getByLabelText("Mã khu vực"), order.zone_id);
    await userEvent.click(within(section).getByRole("button", { name: "Tạo kế hoạch" }));
    await screen.findByRole("heading", { name: `Kế hoạch ${plan.id}` });
    return { section, unmount: page.unmount };
  };

  const makerPage = await renderCreatedPlan("plan-maker", ["01.approve_schedule"]);
  expect(within(makerPage.section).queryByRole("button", { name: "Duyệt kế hoạch" })).not.toBeInTheDocument();
  expect(within(makerPage.section).queryByRole("button", { name: "Công bố kế hoạch" })).not.toBeInTheDocument();
  makerPage.unmount();
  const missingPermissionPage = await renderCreatedPlan("different-user", []);
  expect(within(missingPermissionPage.section).queryByRole("button", { name: "Duyệt kế hoạch" })).not.toBeInTheDocument();
  expect(within(missingPermissionPage.section).queryByRole("button", { name: "Công bố kế hoạch" })).not.toBeInTheDocument();
});

test("proposes a two-step handover for the selected order", async () => {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input); calls.push({ url, init });
    if (url.endsWith("/cleaning/orders")) return jsonResponse([order]);
    if (url.endsWith("/cleaning/handover")) return jsonResponse({ pending: [order] });
    if (url.endsWith(`/cleaning/orders/${order.id}/progress`)) return jsonResponse({ order_id: order.id, progress: 0.5 });
    if (url.endsWith(`/cleaning/orders/${order.id}/items`)) return jsonResponse([item]);
    if (url.endsWith(`/cleaning/orders/${order.id}/handover`)) return jsonResponse({ order: { ...order, pending_receiver: "receiver-id" }, pending: true, notify_manager: false });
    return jsonResponse({ ...order, pending_receiver: "receiver-id" });
  }));
  renderPage();
  await screen.findByText(order.id);
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Chọn phiếu" }), order.id);
  await screen.findByText("Tiến độ tổng: 50%");
  await userEvent.type(screen.getByLabelText("Mã người nhận (để trống nếu báo quản lý)"), "9a02c1e4-3fc2-4f67-bf1e-1892159a5a11");
  await userEvent.click(screen.getByRole("button", { name: "Đề xuất bàn giao" }));
  expect(await screen.findByRole("status")).toHaveTextContent("chờ người nhận xác nhận");
  const handoverCall = calls.find((call) => call.url.endsWith(`/cleaning/orders/${order.id}/handover`));
  expect(handoverCall?.init?.method).toBe("POST");
  expect(JSON.parse(String(handoverCall?.init?.body))).toEqual({ receiver_id: "9a02c1e4-3fc2-4f67-bf1e-1892159a5a11" });
  expect(new Headers(handoverCall?.init?.headers).get("X-Site-Id")).toBe("site-a");
});

test.each([
  ["another-user", false],
  ["cleaning-reviewer", true],
])("only the pending receiver can accept a handover (%s)", async (pendingReceiver, canAccept) => {
  const detail = { ...order, pending_receiver: pendingReceiver };
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/cleaning/orders")) return jsonResponse([detail]);
    if (url.endsWith("/cleaning/handover")) return jsonResponse({ pending: [detail], notify_manager: [] });
    if (url.endsWith(`/cleaning/orders/${order.id}/items`)) return jsonResponse([item]);
    if (url.endsWith(`/cleaning/orders/${order.id}/progress`)) return jsonResponse({ order_id: order.id, progress: 0.5 });
    return jsonResponse(detail);
  }));
  renderPage("cleaning-reviewer", []);
  await screen.findByText(order.id);
  await userEvent.selectOptions(screen.getByRole("combobox", { name: "Chọn phiếu" }), order.id);
  if (canAccept) expect(await screen.findByRole("button", { name: "Xác nhận nhận bàn giao" })).toBeInTheDocument();
  else expect(await screen.findByRole("heading", { name: `Phiếu ${order.id}` })).toBeInTheDocument();
  if (!canAccept) expect(screen.queryByRole("button", { name: "Xác nhận nhận bàn giao" })).not.toBeInTheDocument();
});
