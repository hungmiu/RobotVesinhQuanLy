import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";

import { AuthProvider } from "../auth";
import App from "../App";

const employee = { id: "employee-1", code: "EMP-01", name: "Lan", skills: ["cleaning"], state: "active" };
const robot = { id: "robot-1", model_id: "model-1", serial: "SN-01", asset_code: "RB-01", state: "ready" };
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

function mockResources() {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    let body: unknown = [];
    if (url.endsWith("/employees")) body = [employee];
    else if (url.endsWith("/robots")) body = [robot];
    else if (url.endsWith("/placements")) body = [placement];
    else if (url.endsWith("/shifts")) body = [shift];
    else if (url.endsWith("/assignments")) body = init?.method === "POST" ? assignment : [assignment];
    else if (url.endsWith("/runs")) body = init?.method === "POST" ? run : [run];
    return { ok: true, json: async () => body, text: async () => "" } as Response;
  }));
  return calls;
}

function renderResources(role: "QL" | "VH") {
  return render(
    <MemoryRouter initialEntries={["/resources"]}>
      <AuthProvider initialRole={role}><App /></AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => vi.unstubAllGlobals());

test("UC 02.02 creates an assignment with the selected employee, robot, and shift", async () => {
  const calls = mockResources();
  renderResources("QL");
  const user = userEvent.setup();
  expect(await screen.findByText("EMP-01 · Lan · active")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Tạo phân công" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã tạo phân công assignment-1");
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/assignments") && call.init?.method === "POST")).toBe(true));
  const post = calls.find((call) => call.url.endsWith("/assignments") && call.init?.method === "POST");
  expect(JSON.parse(String(post?.init?.body))).toMatchObject({
    item_id: "00000000-0000-0000-0000-000000000001",
    employee_id: employee.id,
    robot_id: robot.id,
    shift_id: shift.id,
    required_skill: "cleaning",
    required_capability: "wet_scrub",
  });
});

test("UC 02.03 records a run and displays its reconciliation state", async () => {
  const calls = mockResources();
  renderResources("VH");
  const user = userEvent.setup();
  await screen.findByText("EMP-01 · Lan · active");
  await user.type(screen.getByLabelText("Mã lượt"), "vendor-run-1");
  await user.type(screen.getByLabelText("Diện tích (m²)"), "42");
  await user.selectOptions(screen.getByLabelText("Phân công (không bắt buộc)"), assignment.id);
  await user.click(screen.getByRole("button", { name: "Ghi lượt chạy" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã ghi lượt vendor-run-1");
  const post = calls.find((call) => call.url.endsWith("/runs") && call.init?.method === "POST");
  expect(post).toBeDefined();
  expect(JSON.parse(String(post?.init?.body))).toMatchObject({
    placement_id: placement.id,
    external_run: "vendor-run-1",
    area_m2: "42",
    assignment_id: "assignment-1",
  });
});
