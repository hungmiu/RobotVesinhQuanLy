import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, vi } from "vitest";

import { AuthProvider } from "../auth";
import App from "../App";

const balance = {
  site_id: "site-1",
  warehouse_id: "warehouse-1",
  lot_id: "lot-1",
  material_id: "material-1",
  on_hand: "10",
  reserved: "1",
  available: "9",
  minimum: "3",
  version: 1,
  warehouse_code: "WH-01",
  warehouse_name: "Kho chính",
  material_code: "SOAP",
  material_name: "Dung dịch",
  base_unit: "L",
  lot_code: "LOT-A",
  expires_on: null,
  low_stock: false,
};
const lowStockAlert = {
  site_id: "site-1",
  warehouse_id: "warehouse-1",
  warehouse_code: "WH-01",
  warehouse_name: "Kho chính",
  material_id: "material-1",
  material_code: "SOAP",
  material_name: "Dung dịch",
  base_unit: "L",
  minimum: "12",
  available: "9",
  lot_count: 2,
};
const pendingCount = {
  id: "count-1",
  warehouse_id: "warehouse-1",
  lot_id: "lot-1",
  expected: "10",
  actual: "8",
  difference: "-2",
  counted_by: "maker-1",
  state: "pending",
  decision_reason: null,
};
const staleCount = { ...pendingCount, id: "count-stale", state: "stale" };

function mockFetch(countRows = [pendingCount]) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    let body: unknown = {};
    if (url.endsWith("/balances")) body = [balance];
    else if (url.endsWith("/alerts/low-stock")) body = [lowStockAlert];
    else if (url.endsWith("/minimum")) body = { ...lowStockAlert, low_stock: true };
    else if (url.endsWith("/documents")) body = { id: "document-1", state: "draft" };
    else if (url.endsWith("/post")) body = { id: "document-1", state: "posted" };
    else if (url.endsWith("/counts")) body = init?.method === "POST"
      ? { ...pendingCount, id: "created-count", actual: "8", difference: "-2" }
      : countRows;
    else if (url.includes("/counts/") && url.endsWith("/decision")) {
      const decision = JSON.parse(String(init?.body)) as { approve: boolean; reason?: string };
      body = { ...countRows[0], state: decision.approve ? "approved" : "rejected", decision_reason: decision.reason ?? null };
    }
    else if (url.endsWith("/replenishments")) body = { id: "request-1", state: "pending" };
    return { ok: true, json: async () => body, text: async () => "" } as Response;
  }));
  return calls;
}

function renderInventory(role: "TK" | "QL" | "QT" = "TK") {
  return render(
    <MemoryRouter initialEntries={["/inventory"]}>
      <AuthProvider initialRole={role}><App /></AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => vi.unstubAllGlobals());

test("route /inventory shows stock by warehouse and lot", async () => {
  mockFetch();
  renderInventory();
  expect(await screen.findByRole("heading", { name: "06. Vật tư" })).toBeInTheDocument();
  expect(await screen.findByText("WH-01 · Kho chính")).toBeInTheDocument();
  expect(screen.getByText("SOAP · Dung dịch / LOT-A")).toBeInTheDocument();
  expect(await screen.findByText(/WH-01 · SOAP — khả dụng 9 L, ngưỡng 12 L \(2 lô\)/)).toBeInTheDocument();
});

test("receipt form creates a draft and posts it explicitly", async () => {
  const calls = mockFetch();
  renderInventory();
  const user = userEvent.setup();
  await screen.findByText("WH-01 · Kho chính");
  await user.type(screen.getByLabelText("Mã chứng từ"), "IN-10");
  await user.click(screen.getByRole("button", { name: "Tạo và ghi sổ" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Chứng từ IN-10 đã ghi sổ (posted)");
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/documents/document-1/post"))).toBe(true));
  const create = calls.find((call) => call.url.endsWith("/documents"));
  expect(JSON.parse(String(create?.init?.body))).toMatchObject({ kind: "receipt", warehouse_id: "warehouse-1", lot_id: "lot-1" });
});

test("count is submitted for independent approval and replenishment stays a separate request", async () => {
  const calls = mockFetch();
  renderInventory();
  const user = userEvent.setup();
  await screen.findByText("WH-01 · Kho chính");
  await user.type(screen.getByLabelText("Số đếm thực tế"), "8");
  await user.click(screen.getByRole("button", { name: "Lưu kiểm kê chờ duyệt" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Chênh lệch -2 L; đang chờ người khác duyệt");

  await user.type(screen.getByLabelText("Số lượng đề nghị bổ sung"), "12");
  await user.click(screen.getByRole("button", { name: "Tạo đề nghị bổ sung" }));
  expect(await screen.findByRole("status")).toHaveTextContent("số dư chưa thay đổi");
  expect(calls.some((call) => call.url.endsWith("/counts"))).toBe(true);
  expect(calls.some((call) => call.url.endsWith("/replenishments"))).toBe(true);
});

test("QL can approve a pending count from a different user", async () => {
  const calls = mockFetch();
  renderInventory("QL");
  const user = userEvent.setup();
  await user.click(await screen.findByRole("button", { name: "Duyệt điều chỉnh" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Đã duyệt kiểm kê độc lập");
  expect(calls.some((call) => call.url.endsWith("/counts/count-1/decision"))).toBe(true);
});

test("QL must provide a reason to reject a pending count", async () => {
  const calls = mockFetch();
  renderInventory("QL");
  const user = userEvent.setup();
  const reject = await screen.findByRole("button", { name: "Từ chối" });
  expect(reject).toBeDisabled();

  await user.type(screen.getByLabelText("Lý do từ chối count-1"), "Số liệu chưa đủ căn cứ");
  await user.click(reject);

  expect(await screen.findByRole("status")).toHaveTextContent("Đã từ chối phiếu kiểm kê");
  const decision = calls.find((call) => call.url.endsWith("/counts/count-1/decision"));
  expect(JSON.parse(String(decision?.init?.body))).toEqual({ approve: false, reason: "Số liệu chưa đủ căn cứ" });
});

test("QL can only reject a stale count and sees the recount instruction", async () => {
  const calls = mockFetch([staleCount]);
  renderInventory("QL");
  const user = userEvent.setup();

  expect(await screen.findByText(/Phiếu cũ; hãy kiểm kê lại/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Duyệt điều chỉnh" })).not.toBeInTheDocument();
  const reject = screen.getByRole("button", { name: "Từ chối" });
  expect(reject).toBeDisabled();
  await user.type(screen.getByLabelText("Lý do từ chối count-stale"), "Yêu cầu kiểm kê lại");
  await user.click(reject);

  const decision = calls.find((call) => call.url.endsWith("/counts/count-stale/decision"));
  expect(JSON.parse(String(decision?.init?.body))).toEqual({ approve: false, reason: "Yêu cầu kiểm kê lại" });
});

test("QT can set the minimum by warehouse and material", async () => {
  const calls = mockFetch();
  renderInventory("QT");
  const user = userEvent.setup();
  await screen.findByText("WH-01 · Kho chính");
  await user.type(screen.getByLabelText("Mức tối thiểu (L)"), "15");
  await user.click(screen.getByRole("button", { name: "Lưu mức tối thiểu" }));

  expect(await screen.findByRole("status")).toHaveTextContent("Đã đặt mức tối thiểu 15 L cho WH-01 / SOAP");
  const update = calls.find((call) => call.url.endsWith("/materials/material-1/minimum"));
  expect(update?.init?.method).toBe("PUT");
  expect(JSON.parse(String(update?.init?.body))).toEqual({ warehouse_id: "warehouse-1", minimum: "15" });
});
