import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";

import { AuthProvider } from "../auth";
import App from "../App";

const dashboard = {
  site_id: "site-1",
  sampled_at: "2026-12-31T12:00:00Z",
  tickets: { due: 8, unassigned: 2, overdue: 1, closed: 5 },
  open_alerts: 1,
  stale_sources: 1,
  low_stock: 3,
  faulty_robots: 1,
};
const alert = {
  id: "alert-1",
  site_id: "site-1",
  rule_id: "rule-1",
  fingerprint: "feed-down",
  first_at: "2026-12-31T11:59:00Z",
  last_at: "2026-12-31T11:59:00Z",
  count: 2,
  state: "open",
  ack_due: "2026-12-31T12:00:00Z",
  ack_overdue: true,
  owner_id: null,
};

function mockFetch() {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    let body: unknown = {};
    if (url.endsWith("/dashboard")) body = dashboard;
    else if (url.endsWith("/alerts")) body = [alert];
    else if (url.endsWith("/ack")) body = { ...alert, state: "acknowledged", ack_overdue: false, owner_id: "user-1", received_at: "2026-12-31T12:00:00Z" };
    return { ok: true, json: async () => body, text: async () => "" } as Response;
  }));
  return calls;
}

function renderOperations(role: "GS" | "VS" = "GS") {
  return render(
    <MemoryRouter initialEntries={["/operations"]}>
      <AuthProvider initialRole={role}><App /></AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => vi.unstubAllGlobals());

test("route /operations shows dashboard counts and current alerts", async () => {
  mockFetch();
  renderOperations();

  expect(await screen.findByRole("heading", { name: "03. Giám sát tập trung" })).toBeInTheDocument();
  expect(await screen.findByText("Phiếu đến hạn: 8")).toBeInTheDocument();
  expect(screen.getByText("Nguồn dữ liệu quá hạn: 1")).toBeInTheDocument();
  expect(screen.getByText("feed-down · 2 tín hiệu · open · Quá hạn xác nhận")).toBeInTheDocument();
});

test("VS sees assigned alerts without requesting the dashboard and gets a friendly explanation", async () => {
  const calls = mockFetch();
  renderOperations("VS");

  expect(await screen.findByText("Vai trò của bạn chỉ xem cảnh báo được giao.")).toBeInTheDocument();
  expect(await screen.findByText("feed-down · 2 tín hiệu · open · Quá hạn xác nhận")).toBeInTheDocument();
  expect(calls.some((call) => call.url.endsWith("/alerts"))).toBe(true);
  expect(calls.some((call) => call.url.endsWith("/dashboard"))).toBe(false);
});

test("GS can acknowledge an alert and sees acknowledgement status", async () => {
  const calls = mockFetch();
  renderOperations();
  const user = userEvent.setup();

  await user.click(await screen.findByRole("button", { name: "Nhận cảnh báo" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Đã nhận cảnh báo");
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/alerts/alert-1/ack"))).toBe(true));
});

