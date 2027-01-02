import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";

import { AuthProvider } from "../auth";
import App from "../App";

const employee = { id: "employee-1", code: "EMP-01", name: "Lan", skills: ["cleaning"], state: "active" };
const nextEmployee = { id: "employee-2", code: "EMP-02", name: "Minh", skills: ["cleaning"], state: "active" };
const model = { id: "model-1", vendor_id: "vendor-1", code: "MODEL-01", machine_type: "scrubber", capabilities: ["wet_scrub"] };
const robot = { id: "robot-1", model_id: model.id, serial: "SN-01", asset_code: "RB-01", state: "ready" };
const placement = {
  id: "placement-1", site_id: "site-1", robot_id: robot.id, local_code: "RB-01",
  vendor_ref: "vendor-1", placed_at: "2026-12-31T00:00:00Z", removed_at: null,
};
const shift = {
  id: "shift-1", site_id: "site-1", start_at: "2026-12-31T00:00:00Z", end_at: "2027-01-01T00:00:00Z",
};
const assignment = {
  id: "assignment-1", site_id: "site-1", item_id: "00000000-0000-0000-0000-000000000001",
  employee_id: employee.id, robot_id: robot.id, shift_id: shift.id,
  start_at: "2026-12-31T09:00:00Z", end_at: "2026-12-31T10:00:00Z", state: "assigned",
};
const run = {
  id: "run-1", site_id: "site-1", placement_id: placement.id, external_run: "vendor-run-1",
  start_at: "2026-12-31T09:00:00Z", end_at: "2026-12-31T09:30:00Z", status: "complete",
  area_m2: "42", assignment_id: assignment.id, needs_reconciliation: false, obligation_recorded: true,
};
const pendingRun = { ...run, id: "run-pending", external_run: "vendor-run-pending", assignment_id: null, needs_reconciliation: true };

type Call = { url: string; init?: RequestInit };
type MockOptions = { pendingRun?: boolean; failure?: { endpoint: string; method?: string; status: number; detail: string } };

function mockResources(options: MockOptions = {}) {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const path = url.split("?")[0];
    const method = init?.method ?? "GET";
    calls.push({ url, init });
    if (options.failure && path.endsWith(options.failure.endpoint)
        && (!options.failure.method || method === options.failure.method)) {
      return {
        ok: false,
        status: options.failure.status,
        text: async () => JSON.stringify({ detail: options.failure?.detail }),
        json: async () => ({}),
      } as Response;
    }

    let body: unknown = [];
    if (path.endsWith("/resources/employees")) body = method === "POST" ? employee : [employee, nextEmployee];
    else if (path.endsWith("/resources/models")) body = method === "POST" ? model : [model];
    else if (path.endsWith("/resources/robots")) body = method === "POST" ? robot : [robot];
    else if (path.endsWith("/resources/placements") && method === "POST") body = placement;
    else if (path.endsWith("/resources/placements")) body = [placement];
    else if (path.endsWith("/resources/shifts")) body = [shift];
    else if (path.endsWith("/reassign")) body = assignment;
    else if (path.endsWith("/resources/assignments")) body = method === "POST" ? assignment : [assignment];
    else if (path.endsWith("/reconcile")) body = { ...pendingRun, assignment_id: assignment.id, needs_reconciliation: false };
    else if (path.endsWith("/resources/runs")) body = method === "POST" ? run : options.pendingRun ? [pendingRun] : [run];
    else if (path.endsWith("/withdraw")) body = { ...placement, removed_at: "2027-01-01T00:00:00Z" };
    return { ok: true, status: 200, json: async () => body, text: async () => "" } as Response;
  }));
  return calls;
}

function renderResources(permissions: string[]) {
  return render(
    <MemoryRouter initialEntries={["/resources"]}>
      <AuthProvider initialRole="QL" initialPermissions={permissions}><App /></AuthProvider>
    </MemoryRouter>,
  );
}

function posted(calls: Call[], endpoint: string) {
  return calls.find((call) => call.url.endsWith(endpoint) && call.init?.method === "POST");
}

async function waitForResources() {
  expect(await screen.findByText("EMP-01 · Lan · Đang hoạt động")).toBeInTheDocument();
  expect(screen.getByText("RB-01 · SN-01 · Sẵn sàng")).toBeInTheDocument();
}

afterEach(() => vi.unstubAllGlobals());

test("02.catalog creates an employee with the employee schema body", async () => {
  const calls = mockResources();
  renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.type(screen.getByLabelText("Mã nhân viên"), "EMP-03");
  await user.type(screen.getByLabelText("Tên nhân viên"), "Hoa");
  await user.type(screen.getByLabelText("Kỹ năng (phân cách bằng dấu phẩy)"), "cleaning, polishing");
  await user.click(screen.getByRole("button", { name: "Thêm nhân viên" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã thêm nhân viên EMP-01");
  expect(JSON.parse(String(posted(calls, "/resources/employees")?.init?.body))).toEqual({
    code: "EMP-03", name: "Hoa", skills: ["cleaning", "polishing"],
  });
});

test("02.catalog loads models and creates a robot model with vendor id and capabilities", async () => {
  const calls = mockResources();
  renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.type(screen.getByLabelText("Mã nhà cung cấp"), "vendor-2");
  await user.type(screen.getByLabelText("Mã mẫu robot"), "MODEL-02");
  await user.type(screen.getByLabelText("Loại máy"), "sweeper");
  await user.type(screen.getByLabelText("Chức năng (phân cách bằng dấu phẩy)"), "dry_sweep, vacuum");
  await user.click(screen.getByRole("button", { name: "Thêm mẫu robot" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã thêm mẫu robot MODEL-01");
  expect(calls.some((call) => call.url.endsWith("/resources/models") && !call.init?.method)).toBe(true);
  expect(JSON.parse(String(posted(calls, "/resources/models")?.init?.body))).toEqual({
    vendor_id: "vendor-2", code: "MODEL-02", machine_type: "sweeper", capabilities: ["dry_sweep", "vacuum"],
  });
});

test("02.catalog creates a robot using a loaded model selection", async () => {
  const calls = mockResources();
  renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.selectOptions(screen.getByLabelText("Mẫu robot"), model.id);
  await user.type(screen.getByLabelText("Số sê-ri"), "SN-02");
  await user.type(screen.getByLabelText("Mã tài sản robot"), "RB-02");
  await user.click(screen.getByRole("button", { name: "Thêm robot" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã thêm robot RB-01");
  expect(JSON.parse(String(posted(calls, "/resources/robots")?.init?.body))).toEqual({
    model_id: model.id, serial: "SN-02", asset_code: "RB-02",
  });
});

test("02.catalog places a selected robot at the site", async () => {
  const calls = mockResources();
  renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.type(screen.getByLabelText("Mã robot tại cơ sở"), "FLOOR-ROBOT-1");
  await user.type(screen.getByLabelText("Mã tham chiếu hãng"), "device-77");
  await user.click(screen.getByRole("button", { name: "Đặt robot" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã đặt robot RB-01 tại cơ sở");
  const body = JSON.parse(String(posted(calls, "/resources/placements")?.init?.body));
  expect(body).toMatchObject({ robot_id: robot.id, local_code: "FLOOR-ROBOT-1", vendor_ref: "device-77" });
  expect(Number.isNaN(Date.parse(body.placed_at))).toBe(false);
});

test("02.catalog withdraws an active placement", async () => {
  const calls = mockResources();
  renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.click(screen.getByRole("button", { name: "Rút RB-01" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã rút robot RB-01 khỏi cơ sở");
  const call = posted(calls, "/resources/placements/placement-1/withdraw");
  expect(call).toBeDefined();
  expect(JSON.parse(String(call?.init?.body))).toEqual({ removed_at: expect.any(String) });
});

test("02.assign creates an assignment with the selected employee, robot, and shift", async () => {
  const calls = mockResources();
  renderResources(["02.assign"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.click(screen.getByRole("button", { name: "Tạo phân công" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã tạo phân công assignment-1");
  expect(JSON.parse(String(posted(calls, "/resources/assignments")?.init?.body))).toMatchObject({
    item_id: "00000000-0000-0000-0000-000000000001",
    employee_id: employee.id,
    robot_id: robot.id,
    shift_id: shift.id,
    required_skill: "cleaning",
    required_capability: "wet_scrub",
  });
});

test("02.assign reassigns an assignment to the selected employee", async () => {
  const calls = mockResources();
  renderResources(["02.assign"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.selectOptions(screen.getByLabelText("Người nhận mới assignment-1"), nextEmployee.id);
  await user.click(screen.getByRole("button", { name: "Đổi người" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã đổi người cho phân công assignment-1");
  expect(JSON.parse(String(posted(calls, "/resources/assignments/assignment-1/reassign")?.init?.body))).toEqual({
    employee_id: nextEmployee.id, robot_id: robot.id,
  });
});

test("02.record_run records a run with the selected placement and assignment", async () => {
  const calls = mockResources();
  renderResources(["02.record_run"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.type(screen.getByLabelText("Mã lượt"), "vendor-run-new");
  await user.type(screen.getByLabelText("Diện tích (m²)"), "42");
  await user.selectOptions(screen.getByLabelText("Phân công (không bắt buộc)"), assignment.id);
  await user.click(screen.getByRole("button", { name: "Ghi lượt chạy" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã ghi lượt vendor-run-1");
  expect(JSON.parse(String(posted(calls, "/resources/runs")?.init?.body))).toMatchObject({
    placement_id: placement.id,
    external_run: "vendor-run-new",
    area_m2: "42",
    assignment_id: assignment.id,
    status: "complete",
    warning: false,
  });
});

test("02.record_run reconciles a run that needs reconciliation", async () => {
  const calls = mockResources({ pendingRun: true });
  renderResources(["02.record_run"]);
  const user = userEvent.setup();
  await waitForResources();
  expect(await screen.findByText(/vendor-run-pending · Hoàn tất/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Đối soát" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã đối soát lượt vendor-run-pending");
  expect(JSON.parse(String(posted(calls, "/resources/runs/run-pending/reconcile")?.init?.body))).toEqual({
    assignment_id: assignment.id,
  });
});

test("resource actions are hidden without their permissions and shown with a positive control", async () => {
  mockResources({ pendingRun: true });
  const denied = renderResources(["02.view_runs"]);
  await waitForResources();
  expect(screen.queryByRole("button", { name: "Thêm nhân viên" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Đặt robot" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Tạo phân công" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Đối soát" })).not.toBeInTheDocument();

  denied.unmount();
  renderResources(["02.catalog", "02.assign", "02.record_run"]);
  await waitForResources();
  expect(screen.getByRole("button", { name: "Thêm nhân viên" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Đặt robot" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Tạo phân công" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Ghi lượt chạy" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Đối soát" })).toBeInTheDocument();
});

test("403 from the server displays a Vietnamese permission message", async () => {
  mockResources({ failure: { endpoint: "/resources/employees", method: "POST", status: 403, detail: "permission denied" } });
  renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.type(screen.getByLabelText("Mã nhân viên"), "EMP-03");
  await user.type(screen.getByLabelText("Tên nhân viên"), "Hoa");
  await user.click(screen.getByRole("button", { name: "Thêm nhân viên" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("Bạn không có quyền thực hiện thao tác này");
});

test("409 from the server displays a Vietnamese conflict message", async () => {
  mockResources({ failure: { endpoint: "/resources/employees", method: "POST", status: 409, detail: "already exists" } });
  renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.type(screen.getByLabelText("Mã nhân viên"), "EMP-03");
  await user.type(screen.getByLabelText("Tên nhân viên"), "Hoa");
  await user.click(screen.getByRole("button", { name: "Thêm nhân viên" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("Dữ liệu đang xung đột hoặc đã thay đổi");
});
