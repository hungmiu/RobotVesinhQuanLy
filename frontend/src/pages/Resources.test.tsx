import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";

import { AuthProvider } from "../auth";
import App from "../App";

const employee = { id: "employee-1", user_id: "user-employee-1", code: "EMP-01", name: "Lan", skills: ["cleaning"], state: "active" };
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
const device = { id: "device-1", org_id: "org-1", serial: "WR-01", kind: "wristband", state: "ready" };
const binding = {
  id: "binding-1", site_id: "site-1", device_id: device.id, employee_id: employee.id, shift_id: shift.id,
  start_at: "2026-12-31T09:00:00Z", end_at: "2026-12-31T17:00:00Z", issued_by: "user-checker", state: "active", returned_at: null,
};
const position = {
  id: "position-1", site_id: "site-1", binding_id: binding.id, employee_id: employee.id, source_id: device.id,
  floor_id: "floor-1", zone_id: "zone-1", map_id: null, calibrated: true, precision: "zone",
  measured_at: "2027-01-02T01:00:00Z", received_at: "2027-01-02T01:00:05Z", expires_at: "2027-01-02T01:05:05Z",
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
type TestRework = {
  id: string; site_id: string; assignment_id: string; location: string; reason: string; created_by: string;
  state: string; handler_id: string | null; completed_by: string | null; reviewer_id: string | null;
};
type TestMaintenance = {
  id: string; site_id: string; placement_id: string; technician_id: string; reason: string; state: string;
  test_result: string | null; returned_at: string | null; accepted_by: string | null;
};
const rework: TestRework = {
  id: "rework-1", site_id: "site-1", assignment_id: assignment.id, location: "Hành lang A", reason: "Còn vết bẩn",
  created_by: "user-creator", state: "open", handler_id: null, completed_by: null, reviewer_id: null,
};
const assignedRework = { ...rework, state: "assigned", handler_id: nextEmployee.id };
const waitingReviewRework = { ...assignedRework, state: "waiting_review", completed_by: employee.id };
const maintenance: TestMaintenance = {
  id: "maintenance-1", site_id: "site-1", placement_id: placement.id, technician_id: employee.id,
  reason: "Thay chổi", state: "open", test_result: null, returned_at: null, accepted_by: null,
};
const testedMaintenance = { ...maintenance, state: "tested", test_result: "pass" };
const availability = { robot_id: robot.id, state: "ready", available: true, blocked_reason: null, maintenance_id: null };

type Call = { url: string; init?: RequestInit };
type MockOptions = {
  pendingRun?: boolean;
  reworks?: TestRework[];
  maintenance?: TestMaintenance[];
  bindings?: typeof binding[];
  position?: typeof position | null;
  failure?: { endpoint: string; method?: string; status: number; detail: string };
};

function mockResources(options: MockOptions = {}) {
  const calls: Call[] = [];
  let reworkRows: TestRework[] = options.reworks ?? [];
  let maintenanceRows: TestMaintenance[] = options.maintenance ?? [];
  let bindingRows: typeof binding[] = options.bindings ?? [];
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
    else if (path.endsWith("/resources/devices") && method === "POST") body = { ...device, ...JSON.parse(String(init?.body)) };
    else if (path.endsWith("/resources/bindings") && method === "POST") {
      body = { ...binding, ...JSON.parse(String(init?.body)) };
      bindingRows = [body as typeof binding];
    } else if (path.endsWith("/resources/bindings")) body = bindingRows;
    else if (path.endsWith("/resources/bindings/binding-1/return")) {
      const returnBody = JSON.parse(String(init?.body));
      body = { ...binding, state: returnBody.lost ? "lost" : "returned", returned_at: returnBody.returned_at };
      bindingRows = [body as typeof binding];
    } else if (/\/resources\/positions\/[^/]+$/.test(path)) body = options.position === undefined ? null : options.position;
    else if (path.endsWith("/resources/models")) body = method === "POST" ? model : [model];
    else if (path.endsWith("/resources/robots")) body = method === "POST" ? robot : [robot];
    else if (path.endsWith("/resources/placements") && method === "POST") body = placement;
    else if (path.endsWith("/resources/placements")) body = [placement];
    else if (path.endsWith("/resources/shifts")) body = [shift];
    else if (path.endsWith("/reassign")) body = assignment;
    else if (path.endsWith("/resources/assignments")) body = method === "POST" ? assignment : [assignment];
    else if (path.endsWith("/reconcile")) body = { ...pendingRun, assignment_id: assignment.id, needs_reconciliation: false };
    else if (path.endsWith("/resources/runs")) body = method === "POST" ? run : options.pendingRun ? [pendingRun] : [run];
    else if (path.endsWith("/resources/reworks") && method === "POST") {
      body = { ...rework, id: "rework-new" };
      reworkRows = [body as TestRework];
    } else if (path.endsWith("/resources/reworks")) body = reworkRows;
    else if (path.endsWith("/resources/maintenance") && method === "POST") {
      body = { ...maintenance, id: "maintenance-new" };
      maintenanceRows = [body as TestMaintenance];
    } else if (path.endsWith("/resources/maintenance")) body = maintenanceRows;
    else if (path.endsWith("/availability")) body = availability;
    else if (path.endsWith("/state") && method === "PATCH") body = { ...robot, state: JSON.parse(String(init?.body)).state };
    else if (path.endsWith("/verify")) body = { ...waitingReviewRework, state: "verified" };
    else if (path.endsWith("/complete")) body = waitingReviewRework;
    else if (path.endsWith("/assign")) body = assignedRework;
    else if (path.endsWith("/test")) body = { ...testedMaintenance, test_result: JSON.parse(String(init?.body)).result };
    else if (path.endsWith("/accept")) body = { ...testedMaintenance, state: "closed" };
    else if (path.endsWith("/withdraw")) body = { ...placement, removed_at: "2027-01-01T00:00:00Z" };
    return { ok: true, status: 200, json: async () => body, text: async () => "" } as Response;
  }));
  return calls;
}

function renderResources(permissions: string[], userId = "user-checker") {
  return render(
    <MemoryRouter initialEntries={["/resources"]}>
      <AuthProvider initialRole="QL" initialUserId={userId} initialPermissions={permissions}><App /></AuthProvider>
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
  expect(screen.queryByRole("button", { name: "Thêm thiết bị" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Gắn thiết bị" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Xem vị trí" })).toBeInTheDocument();

  denied.unmount();
  renderResources(["02.catalog", "02.assign", "02.record_run"]);
  await waitForResources();
  expect(screen.getByRole("button", { name: "Thêm nhân viên" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Thêm thiết bị" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Đặt robot" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Tạo phân công" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Gắn thiết bị" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Ghi lượt chạy" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Đối soát" })).toBeInTheDocument();
});

test("02.catalog creates a device at the exact endpoint with serial and kind", async () => {
  const calls = mockResources();
  renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.type(screen.getByLabelText("Số sê-ri thiết bị"), "WR-02");
  await user.clear(screen.getByLabelText("Loại thiết bị"));
  await user.type(screen.getByLabelText("Loại thiết bị"), "badge");
  await user.click(screen.getByRole("button", { name: "Thêm thiết bị" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã thêm thiết bị WR-02");
  expect(JSON.parse(String(posted(calls, "/resources/devices")?.init?.body))).toEqual({ serial: "WR-02", kind: "badge" });
  expect(calls.some((call) => call.url.endsWith("/resources/devices") && !call.init?.method)).toBe(false);
});

test("02.assign lists bindings and creates a binding using selected device, employee, shift, and times", async () => {
  const calls = mockResources({ bindings: [binding] });
  renderResources(["02.assign"]);
  const user = userEvent.setup();
  await waitForResources();
  expect(screen.getAllByText(/Thiết bị · device-1/)).toHaveLength(2);
  expect(calls.some((call) => call.url.endsWith("/resources/bindings") && !call.init?.method)).toBe(true);
  await user.selectOptions(screen.getByLabelText("Thiết bị để gắn"), device.id);
  await user.selectOptions(screen.getByLabelText("Nhân viên nhận thiết bị"), nextEmployee.id);
  await user.selectOptions(screen.getByLabelText("Ca nhận thiết bị"), shift.id);
  await user.clear(screen.getByLabelText("Bắt đầu gắn"));
  await user.type(screen.getByLabelText("Bắt đầu gắn"), "2027-01-02T09:15");
  await user.clear(screen.getByLabelText("Kết thúc gắn"));
  await user.type(screen.getByLabelText("Kết thúc gắn"), "2027-01-02T17:45");
  await user.click(screen.getByRole("button", { name: "Gắn thiết bị" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã gắn thiết bị");
  const body = JSON.parse(String(posted(calls, "/resources/bindings")?.init?.body));
  expect(body).toEqual({
    device_id: device.id,
    employee_id: nextEmployee.id,
    shift_id: shift.id,
    start_at: new Date("2027-01-02T09:15").toISOString(),
    end_at: new Date("2027-01-02T17:45").toISOString(),
  });
});

test("02.accept_part can return a binding and submits returned_at with the lost checkbox", async () => {
  const calls = mockResources({ bindings: [binding] });
  renderResources(["02.accept_part"]);
  const user = userEvent.setup();
  expect(await screen.findByText("EMP-01 · Lan · Đang hoạt động")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Gắn thiết bị" })).not.toBeInTheDocument();
  await user.click(screen.getByLabelText("Làm mất thiết bị"));
  await user.click(screen.getByRole("button", { name: "Trả thiết bị" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã ghi nhận thiết bị bị mất");
  const call = posted(calls, "/resources/bindings/binding-1/return");
  expect(call).toBeDefined();
  expect(JSON.parse(String(call?.init?.body))).toEqual({ returned_at: expect.any(String), lost: true });
  expect(Number.isNaN(Date.parse(JSON.parse(String(call?.init?.body)).returned_at))).toBe(false);
});

test("02.assign and 02.view_runs reveal position lookup; a null response says there is no position", async () => {
  const calls = mockResources({ position: null });
  const denied = renderResources(["02.catalog"]);
  await waitForResources();
  expect(screen.queryByRole("button", { name: "Xem vị trí" })).not.toBeInTheDocument();
  denied.unmount();

  renderResources(["02.view_runs"]);
  const user = userEvent.setup();
  await waitForResources();
  expect(screen.getByRole("button", { name: "Xem vị trí" })).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Xem vị trí" }));
  expect(await screen.findByText("Chưa có vị trí.")).toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith(`/resources/positions/${employee.id}`) && !call.init?.method)).toBe(true);
});

test("position lookup displays the coarse location returned by the server", async () => {
  const calls = mockResources({ position });
  renderResources(["02.assign"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.click(screen.getByRole("button", { name: "Xem vị trí" }));
  expect(await screen.findByText(/Vị trí thô từ thiết bị: tầng floor-1 · khu vực zone-1 · độ chính xác zone · đã hiệu chuẩn/)).toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith(`/resources/positions/${employee.id}`) && !call.init?.method)).toBe(true);
});

test("device API 403 and 409 errors display Vietnamese messages", async () => {
  const deniedCalls = mockResources({ failure: { endpoint: "/resources/devices", method: "POST", status: 403, detail: "permission denied" } });
  const denied = renderResources(["02.catalog"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.type(screen.getByLabelText("Số sê-ri thiết bị"), "WR-02");
  await user.click(screen.getByRole("button", { name: "Thêm thiết bị" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Bạn không có quyền thực hiện thao tác này");
  expect(posted(deniedCalls, "/resources/devices")).toBeDefined();
  denied.unmount();

  vi.unstubAllGlobals();
  mockResources({ failure: { endpoint: "/resources/devices", method: "POST", status: 409, detail: "serial exists" } });
  const second = renderResources(["02.catalog"]);
  const secondUser = userEvent.setup();
  await waitForResources();
  await secondUser.type(screen.getByLabelText("Số sê-ri thiết bị"), "WR-03");
  await secondUser.click(screen.getByRole("button", { name: "Thêm thiết bị" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Dữ liệu đã thay đổi hoặc thao tác không phù hợp trạng thái hiện tại");
  second.unmount();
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

  expect(await screen.findByRole("alert")).toHaveTextContent("Dữ liệu đã thay đổi hoặc thao tác không phù hợp trạng thái hiện tại");
});

test("02.view_runs creates a rework with the selected assignment and exact body", async () => {
  const calls = mockResources();
  renderResources(["02.view_runs"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.selectOptions(screen.getByLabelText("Phân công cho phiếu làm lại"), assignment.id);
  await user.type(screen.getByLabelText("Vị trí cần làm lại"), "Hành lang A");
  await user.type(screen.getByLabelText("Lý do làm lại"), "Còn vết bẩn");
  await user.click(screen.getByRole("button", { name: "Tạo phiếu làm lại" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã tạo phiếu làm lại rework-new");
  expect(JSON.parse(String(posted(calls, "/resources/reworks")?.init?.body))).toEqual({
    assignment_id: assignment.id, location: "Hành lang A", reason: "Còn vết bẩn",
  });
});

test("02.assign assigns a rework to the selected employee", async () => {
  const calls = mockResources({ reworks: [rework] });
  renderResources(["02.assign"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.selectOptions(screen.getByLabelText("Nhân viên nhận làm lại rework-1"), nextEmployee.id);
  await user.click(screen.getByRole("button", { name: "Giao làm lại" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã giao phiếu làm lại rework-1");
  expect(JSON.parse(String(posted(calls, "/resources/reworks/rework-1/assign")?.init?.body))).toEqual({ handler_id: nextEmployee.id });
});

test("02.accept_part completes an assigned rework without a request body", async () => {
  const calls = mockResources({ reworks: [assignedRework] });
  renderResources(["02.accept_part"]);
  const user = userEvent.setup();
  expect(await screen.findByText("EMP-01 · Lan · Đang hoạt động")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Báo làm lại hoàn tất" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã báo hoàn tất phiếu làm lại rework-1");
  const call = posted(calls, "/resources/reworks/rework-1/complete");
  expect(call?.init?.method).toBe("POST");
  expect(call?.init?.body).toBeUndefined();
});

test("02.view_runs verifies rework with passed true and hides the action from its performer", async () => {
  const calls = mockResources({ reworks: [waitingReviewRework] });
  const performer = renderResources(["02.view_runs"], employee.user_id);
  await waitForResources();
  expect(screen.queryByRole("button", { name: "Xác nhận làm lại đạt" })).not.toBeInTheDocument();
  expect(screen.getByText("Người thực hiện không thể tự xác nhận.")).toBeInTheDocument();

  performer.unmount();
  renderResources(["02.view_runs"], "user-checker");
  const user = userEvent.setup();
  await waitForResources();
  await user.click(screen.getByRole("button", { name: "Xác nhận làm lại đạt" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Đã xác nhận phiếu làm lại rework-1");
  expect(JSON.parse(String(posted(calls, "/resources/reworks/rework-1/verify")?.init?.body))).toEqual({ passed: true });
});

test("02.maintain_robot creates maintenance from the selected robot placement", async () => {
  const calls = mockResources();
  renderResources(["02.maintain_robot"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.selectOptions(screen.getByLabelText("Robot cần bảo trì"), robot.id);
  await user.type(screen.getByLabelText("Lý do bảo trì"), "Thay chổi");
  await user.click(screen.getByRole("button", { name: "Tạo hồ sơ bảo trì" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã tạo hồ sơ bảo trì maintenance-new");
  expect(JSON.parse(String(posted(calls, "/resources/maintenance")?.init?.body))).toEqual({
    placement_id: placement.id, reason: "Thay chổi",
  });
});

test("02.maintain_robot records the selected maintenance test result", async () => {
  const calls = mockResources({ maintenance: [maintenance] });
  renderResources(["02.maintain_robot"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.selectOptions(screen.getByLabelText("Kết quả chạy thử maintenance-1"), "fail");
  await user.click(screen.getByRole("button", { name: "Ghi chạy thử" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã ghi kết quả chạy thử hồ sơ maintenance-1");
  expect(JSON.parse(String(posted(calls, "/resources/maintenance/maintenance-1/test")?.init?.body))).toEqual({ result: "fail" });
});

test("02.assign accepts a passed maintenance record without a request body and blocks its technician", async () => {
  const calls = mockResources({ maintenance: [testedMaintenance] });
  const performer = renderResources(["02.assign"], employee.user_id);
  await waitForResources();
  expect(screen.queryByRole("button", { name: "Nghiệm thu bảo trì" })).not.toBeInTheDocument();
  expect(screen.getByText("Người chạy thử không thể tự nghiệm thu.")).toBeInTheDocument();

  performer.unmount();
  renderResources(["02.assign"], "user-checker");
  const user = userEvent.setup();
  await waitForResources();
  await user.click(screen.getByRole("button", { name: "Nghiệm thu bảo trì" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Đã nghiệm thu hồ sơ bảo trì maintenance-1");
  const call = posted(calls, "/resources/maintenance/maintenance-1/accept");
  expect(call?.init?.method).toBe("POST");
  expect(call?.init?.body).toBeUndefined();
});

test("robot availability loads on selection and maintain_robot can patch state", async () => {
  const calls = mockResources();
  renderResources(["02.maintain_robot"]);
  const user = userEvent.setup();
  await waitForResources();
  await waitFor(() => expect(calls.some((call) => call.url.endsWith(`/resources/robots/${robot.id}/availability`))).toBe(true));
  expect(screen.getByText(/Có thể nhận việc · Sẵn sàng/)).toBeInTheDocument();
  await user.selectOptions(screen.getByLabelText("Trạng thái robot"), "offline");
  await user.click(screen.getByRole("button", { name: "Cập nhật trạng thái robot" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã cập nhật trạng thái robot");
  const call = calls.find((item) => item.url.endsWith(`/resources/robots/${robot.id}/state`) && item.init?.method === "PATCH");
  expect(JSON.parse(String(call?.init?.body))).toEqual({ state: "offline" });
});

test("rework and maintenance actions require their router permissions with positive controls", async () => {
  mockResources({ reworks: [rework], maintenance: [maintenance] });
  const denied = renderResources(["02.view_runs"]);
  await waitForResources();
  expect(screen.queryByRole("button", { name: "Giao làm lại" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Báo làm lại hoàn tất" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Ghi chạy thử" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Tạo hồ sơ bảo trì" })).not.toBeInTheDocument();

  denied.unmount();
  renderResources(["02.assign", "02.maintain_robot", "02.view_runs"]);
  await waitForResources();
  expect(screen.getByRole("button", { name: "Giao làm lại" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Tạo phiếu làm lại" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Ghi chạy thử" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Tạo hồ sơ bảo trì" })).toBeInTheDocument();
});

test.each([
  [403, "permission denied", "Bạn không có quyền thực hiện thao tác này"],
  [409, "self check rejected", "Dữ liệu đã thay đổi hoặc thao tác không phù hợp trạng thái hiện tại"],
])("rework verify maps %i to a Vietnamese message", async (status, detail, expected) => {
  mockResources({ reworks: [waitingReviewRework], failure: { endpoint: "/resources/reworks/rework-1/verify", method: "POST", status, detail } });
  renderResources(["02.view_runs"]);
  const user = userEvent.setup();
  await waitForResources();
  await user.click(screen.getByRole("button", { name: "Xác nhận làm lại đạt" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(expected);
});
