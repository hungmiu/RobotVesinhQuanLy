import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";

import App from "../App";
import { AuthProvider } from "../auth";

const customer = { id: "a1ac012e-26f1-4caa-8132-62936400e9ae", org_id: "bfb067e9-6dbe-4c13-b0c6-2e5a541970e3", code: "CUS-1", name: "Khách hàng A" };
const contract = {
  id: "6d97c8bd-6ed0-44e1-8865-bbb73c2a51b4", customer_id: customer.id, code: "CTR-2027-01",
  start: "2027-01-01", end: "2027-12-31", state: "active", site_ids: ["site-a"],
};
const term = {
  id: "fb7ac56b-fd93-4ac9-b7b5-b5080751f31a", contract_id: contract.id,
  file_id: "4206d016-62c5-4e15-9890-ff6548591728", valid_from: "2027-01-01T00:00:00Z",
  valid_to: null, revision: 1, state: "draft" as const, maker_id: "maker-from-server", approved_by_id: null,
};
const obligation = {
  id: "36c36f2b-eec6-4b9b-884a-06c607d71f74", site_id: "site-a", term_id: term.id,
  zone_version_id: "1aab619f-4bc7-4e8d-980a-038bb6c4fe1a", service_id: "b0a62bdc-79a4-4ef7-a8ea-9f266f399120",
  code: "CLEAN-DAILY", unit: "m2", qty: 120, cadence: { freq: "daily" as const, times: ["06:00:00"], duration_minutes: 60, weekdays: [] },
  criteria: {}, maker_id: "maker-from-server", state: "draft" as const, approved_by_id: null,
};
const occurrence = {
  id: "c7898762-77a7-4cf8-a2a2-6b7d5d8c8024", site_id: "site-a", obligation_id: obligation.id,
  slot_at: "2027-01-02T06:00:00Z", due_at: "2027-01-02T07:00:00Z", qty: 120, state: "planned",
};
const settlement = {
  id: "9c845d95-ceeb-40d9-a0b6-773d341d2369", site_id: "site-a", contract_id: contract.id,
  period_start: "2027-01-01", period_end: "2027-01-31", revision: 1, state: "draft", maker_id: "maker-from-server",
  submitted_by_id: null, previous_id: null, reopened_by_id: null, reopen_reason: null, last_edited_by_id: null,
  lines: [{ id: "7f35a1a4-1b6f-4247-9634-e1cc31c0c6b8", settlement_id: "9c845d95-ceeb-40d9-a0b6-773d341d2369",
    occurrence_id: occurrence.id, due_qty: 120, accepted_qty: 120, unit: "m2", basis: {}, reason: null }], confirmations: [],
};

function response(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body, text: async () => JSON.stringify(body) } as Response;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function authenticate() {
  window.sessionStorage.setItem("vclean.auth-session", JSON.stringify({ token: "contracts-test-token",
    expires_at: "2099-01-01T00:00:00Z", site_ids: ["site-a"], site_id: "site-a" }));
}

function renderPage(userId = "reviewer-from-server", permissions = [
  "05.manage_contract", "05.approve_obligation", "05.make_settlement", "05.confirm_provider", "05.respond_sign",
], scopedPermissions: { permission: string; scope_kind: "contract"; scope_id: string }[] = []) {
  return render(<MemoryRouter initialEntries={["/contracts"]}><AuthProvider initialRole="HD" initialUserId={userId}
    initialPermissions={permissions} initialScopedPermissions={scopedPermissions}><App /></AuthProvider></MemoryRouter>);
}

function mockContracts(status?: number, detail = "Lỗi thử nghiệm.") {
  const calls: { url: string; init?: RequestInit }[] = [];
  let customers = [customer]; let contracts = [contract]; let terms = [term]; let obligations = [obligation];
  let settlements = [settlement];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input); const method = init?.method ?? "GET"; calls.push({ url, init });
    if (status && url.endsWith("/contracts/customers") && method === "GET") return response({ detail }, status);
    if (url.endsWith("/contracts/customers") && method === "POST") {
      const created = { ...customer, id: "c8c63a5c-2dd0-48a2-88b7-79af0ba44e32", code: "CUS-NEW", name: "Khách mới" };
      customers = [...customers, created]; return response(created, 201);
    }
    if (url.endsWith("/contracts/contracts") && method === "POST") {
      const created = { ...contract, id: "a42e2b48-01f4-47c8-98f4-6c6a559925c4", code: "CTR-NEW", state: "draft" };
      contracts = [...contracts, created]; return response(created, 201);
    }
    if (url.endsWith("/contracts/contracts") && method === "GET") return response(contracts);
    if (url.includes(`/contracts/contracts/${contract.id}/terms`) && method === "POST" && url.endsWith("/terms")) return response(term, 201);
    if (url.endsWith(`/contracts/contracts/${contract.id}/terms/${term.id}/approve`)) return response({ ...term, state: "approved", approved_by_id: "reviewer-from-server" });
    if (url.endsWith(`/contracts/contracts/${contract.id}/terms`)) return response(terms);
    if (url.endsWith("/contracts/obligations") && method === "POST") return response(obligation, 201);
    if (url.endsWith(`/contracts/obligations/${obligation.id}/approve`)) return response({ ...obligation, state: "approved", approved_by_id: "reviewer-from-server" });
    if (url.includes("/contracts/obligations")) return response(obligations);
    if (url.endsWith(`/contracts/contracts/${contract.id}/occurrences/preview`)
        || url.endsWith(`/contracts/contracts/${contract.id}/occurrences`)) return response({ created: 1, existing: 0, needs_change: 0, conflicts: [], occurrences: [occurrence], obsolete_occurrence_ids: [] });
    if (url.endsWith("/contracts/settlements") && method === "POST") return response(settlement, 201);
    if (url.endsWith("/contracts/settlements") || url.includes("/contracts/settlements?")) return response(settlements);
    if (url.endsWith(`/contracts/settlements/${settlement.id}`)) return response(settlement);
    if (url.endsWith(`/contracts/settlements/${settlement.id}/lines`) && method === "PUT") return response(settlement);
    if (url.endsWith(`/contracts/settlements/${settlement.id}/submit`)) return response({ ...settlement, state: "submitted", submitted_by_id: "submitter-from-server" });
    if (url.endsWith(`/contracts/settlements/${settlement.id}/confirmations`)) return response({ ...settlement, state: "confirmed" });
    if (url.endsWith(`/contracts/settlements/${settlement.id}/reopen`)) return response({ ...settlement, state: "draft", revision: 2, previous_id: settlement.id });
    if (url.endsWith("/contracts/customers")) return response(customers);
    return response([]);
  }));
  return calls;
}

beforeEach(() => { window.sessionStorage.clear(); authenticate(); });
afterEach(() => { vi.unstubAllGlobals(); window.sessionStorage.clear(); });

test.each([
  [403, "Bạn không có quyền thực hiện thao tác này."],
  [409, "Quy tắc đối soát đã thay đổi."],
  [503, "contracts service is not configured"],
])("shows contracts API %s as a readable message", async (status, detail) => {
  mockContracts(status, detail);
  renderPage();
  expect(await screen.findByRole("alert")).toHaveTextContent(detail);
});

test("a contracts 401 returns the browser to server login", async () => {
  mockContracts(401, "Hết phiên.");
  renderPage();
  expect(await screen.findByLabelText("Thông tin xác thực")).toBeInTheDocument();
  expect(window.sessionStorage.getItem("vclean.auth-session")).toBeNull();
});

test("creates a customer and contract with the selected server site", async () => {
  const calls = mockContracts();
  renderPage();
  const customersSection = screen.getByRole("region", { name: "Khách hàng" });
  await userEvent.type(within(customersSection).getByLabelText("Mã khách hàng"), "CUS-NEW");
  await userEvent.type(within(customersSection).getByLabelText("Tên khách hàng"), "Khách mới");
  await userEvent.click(within(customersSection).getByRole("button", { name: "Tạo khách hàng" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Đã tạo khách hàng");

  const contractsSection = screen.getByRole("region", { name: "Hợp đồng và phụ lục" });
  await userEvent.selectOptions(within(contractsSection).getByLabelText("Khách hàng"), customer.id);
  await userEvent.type(within(contractsSection).getByLabelText("Ký hiệu hợp đồng"), "CTR-NEW");
  await userEvent.click(within(contractsSection).getByRole("button", { name: "Tạo hợp đồng tại cơ sở đang chọn" }));
  expect(await screen.findByText(/Đã tạo hợp đồng CTR-NEW/)).toBeInTheDocument();

  const customerCall = calls.find((call) => call.url.endsWith("/contracts/customers") && call.init?.method === "POST");
  expect(JSON.parse(String(customerCall?.init?.body))).toEqual({ code: "CUS-NEW", name: "Khách mới" });
  const contractCall = calls.find((call) => call.url.endsWith("/contracts/contracts") && call.init?.method === "POST");
  expect(JSON.parse(String(contractCall?.init?.body))).toMatchObject({ customer_id: customer.id, code: "CTR-NEW", site_ids: ["site-a"] });
  expect(new Headers(contractCall?.init?.headers).get("Authorization")).toBe("Bearer contracts-test-token");
  expect(new Headers(contractCall?.init?.headers).get("X-Site-Id")).toBe("site-a");
  expect(new Headers(contractCall?.init?.headers).has("X-Role")).toBe(false);
});

test("adds and approves terms, declares obligations, then previews and publishes occurrences", async () => {
  const calls = mockContracts();
  renderPage();
  await screen.findByRole("option", { name: /CUS-1/ });
  const contractsSection = screen.getByRole("region", { name: "Hợp đồng và phụ lục" });
  await userEvent.selectOptions(within(contractsSection).getByLabelText("Hợp đồng đang thao tác"), contract.id);
  const termForm = within(contractsSection);
  await userEvent.type(termForm.getByLabelText("Mã tệp văn bản đã tải"), term.file_id);
  await userEvent.click(termForm.getByRole("button", { name: "Tạo phụ lục" }));
  await userEvent.click(await termForm.findByRole("button", { name: "Duyệt phụ lục" }));

  const obligationSection = screen.getByRole("region", { name: "Nghĩa vụ dịch vụ" });
  await userEvent.selectOptions(within(obligationSection).getByLabelText("Phụ lục"), term.id);
  await userEvent.type(within(obligationSection).getByLabelText("Mã phiên bản khu vực"), obligation.zone_version_id);
  await userEvent.type(within(obligationSection).getByLabelText("Mã dịch vụ"), obligation.service_id);
  await userEvent.type(within(obligationSection).getByLabelText("Mã nghĩa vụ"), obligation.code);
  await userEvent.type(within(obligationSection).getByLabelText("Đơn vị"), obligation.unit);
  await userEvent.click(within(obligationSection).getByRole("button", { name: "Khai báo nghĩa vụ" }));
  await userEvent.click(await within(obligationSection).findByRole("button", { name: "Duyệt nghĩa vụ" }));

  const scheduleSection = screen.getByRole("region", { name: "Lịch dự kiến và công bố" });
  await userEvent.click(within(scheduleSection).getByRole("button", { name: "Xem trước lịch" }));
  expect(await within(scheduleSection).findByText(/Mới 1 · đã có 0/)).toBeInTheDocument();
  await userEvent.click(within(scheduleSection).getByRole("button", { name: "Công bố sang phiếu vệ sinh" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Đã công bố 1 lịch");

  const termCreate = calls.find((call) => call.url.endsWith(`/contracts/contracts/${contract.id}/terms`) && call.init?.method === "POST");
  expect(JSON.parse(String(termCreate?.init?.body))).toMatchObject({ file_id: term.file_id });
  expect(calls.some((call) => call.url.endsWith(`/contracts/contracts/${contract.id}/terms/${term.id}/approve`))).toBe(true);
  const obligationCreate = calls.find((call) => call.url.endsWith("/contracts/obligations") && call.init?.method === "POST");
  expect(JSON.parse(String(obligationCreate?.init?.body))).toMatchObject({ term_id: term.id, zone_version_id: obligation.zone_version_id,
    service_id: obligation.service_id, cadence: { freq: "daily", times: ["06:00:00"] } });
  expect(calls.some((call) => call.url.endsWith(`/contracts/obligations/${obligation.id}/approve`))).toBe(true);
  expect(calls.some((call) => call.url.endsWith(`/contracts/contracts/${contract.id}/occurrences/preview`))).toBe(true);
  expect(calls.some((call) => call.url.endsWith(`/contracts/contracts/${contract.id}/occurrences`))).toBe(true);
});

test("hides approval when the caller is the maker and when the permission is missing", async () => {
  mockContracts();
  const ownPage = renderPage("maker-from-server");
  await screen.findByRole("option", { name: /CTR-2027-01/ });
  await userEvent.selectOptions(screen.getByLabelText("Hợp đồng đang thao tác"), contract.id);
  expect(screen.queryByRole("button", { name: "Duyệt phụ lục" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Duyệt nghĩa vụ" })).not.toBeInTheDocument();
  ownPage.unmount();

  mockContracts();
  renderPage("reviewer-from-server", ["05.manage_contract"]);
  await screen.findByRole("option", { name: /CTR-2027-01/ });
  await userEvent.selectOptions(screen.getByLabelText("Hợp đồng đang thao tác"), contract.id);
  expect(await screen.findByRole("button", { name: "Duyệt phụ lục" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Duyệt nghĩa vụ" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Tạo kỳ đối soát" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Ghi xác nhận" })).not.toBeInTheDocument();
});

test("settlement confirmation offers and submits only the side granted to the caller", async () => {
  const calls = mockContracts();
  renderPage("provider-reviewer", ["05.make_settlement", "05.confirm_provider"]);
  await screen.findByRole("option", { name: /CTR-2027-01/ });
  await userEvent.selectOptions(screen.getByLabelText("Hợp đồng đang thao tác"), contract.id);
  const section = screen.getByRole("region", { name: "Đối soát khối lượng" });
  await userEvent.click(within(section).getByRole("button", { name: "Tạo kỳ đối soát" }));
  expect(await within(section).findByRole("heading", { name: `Kỳ ${settlement.id}` })).toBeInTheDocument();
  expect(within(section).getByLabelText("Bên xác nhận")).toHaveValue("provider");
  expect(within(section).getByRole("option", { name: "Nhà cung cấp" })).toBeInTheDocument();
  expect(within(section).queryByRole("option", { name: "Khách hàng" })).not.toBeInTheDocument();
  expect(within(section).getByRole("button", { name: "Ghi xác nhận" })).toBeInTheDocument();
  await userEvent.click(within(section).getByRole("button", { name: "Ghi xác nhận" }));
  const confirmCall = calls.find((call) => call.url.endsWith(`/contracts/settlements/${settlement.id}/confirmations`));
  expect(JSON.parse(String(confirmCall?.init?.body))).toMatchObject({ side: "provider" });
});

test("a contract-scoped customer permission only exposes confirmation for its contract", async () => {
  const otherContract = { ...contract, id: "fce4865a-ce52-43b3-bb98-2743b419deed", code: "CTR-OTHER" };
  const otherSettlement = { ...settlement, id: "1fe4865a-ce52-43b3-bb98-2743b419deed", contract_id: otherContract.id };
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/contracts/customers")) return response([customer]);
    if (url.endsWith("/contracts/contracts")) return response([contract, otherContract]);
    if (url.includes("/contracts/settlements?contract_id=")) {
      return response(url.includes(otherContract.id) ? [otherSettlement] : [settlement]);
    }
    if (url.endsWith("/contracts/settlements")) return response([settlement, otherSettlement]);
    if (url.endsWith(`/contracts/settlements/${settlement.id}`)) return response(settlement);
    if (url.endsWith(`/contracts/settlements/${otherSettlement.id}`)) return response(otherSettlement);
    return response([]);
  }));
  renderPage("customer-user", [], [{ permission: "05.respond_sign", scope_kind: "contract", scope_id: contract.id }]);
  const contractPicker = await screen.findByLabelText("Hợp đồng đang thao tác");
  await userEvent.selectOptions(contractPicker, contract.id);
  await userEvent.click(await screen.findByRole("button", { name: settlement.id }));
  await screen.findByRole("heading", { name: `Kỳ ${settlement.id}` });
  expect(screen.getByRole("button", { name: "Ghi xác nhận" })).toBeInTheDocument();

  await userEvent.selectOptions(contractPicker, otherContract.id);
  await userEvent.click(await screen.findByRole("button", { name: otherSettlement.id }));
  await screen.findByRole("heading", { name: `Kỳ ${otherSettlement.id}` });
  expect(screen.queryByRole("button", { name: "Ghi xác nhận" })).not.toBeInTheDocument();
});

test("a user with neither site-wide nor scoped customer permission cannot confirm", async () => {
  mockContracts();
  renderPage("customer-user", []);
  await userEvent.selectOptions(await screen.findByLabelText("Hợp đồng đang thao tác"), contract.id);
  await userEvent.click(await screen.findByRole("button", { name: settlement.id }));
  await screen.findByRole("heading", { name: `Kỳ ${settlement.id}` });
  expect(screen.queryByRole("button", { name: "Ghi xác nhận" })).not.toBeInTheDocument();
});

test("rejects an empty obligation quantity with a field error before sending", async () => {
  const calls = mockContracts();
  renderPage();
  await screen.findByRole("option", { name: /CTR-2027-01/ });
  const contractsSection = screen.getByRole("region", { name: "Hợp đồng và phụ lục" });
  await userEvent.selectOptions(within(contractsSection).getByLabelText("Hợp đồng đang thao tác"), contract.id);

  const obligationSection = screen.getByRole("region", { name: "Nghĩa vụ dịch vụ" });
  await userEvent.selectOptions(within(obligationSection).getByLabelText("Phụ lục"), term.id);
  await userEvent.type(within(obligationSection).getByLabelText("Mã phiên bản khu vực"), obligation.zone_version_id);
  await userEvent.type(within(obligationSection).getByLabelText("Mã dịch vụ"), obligation.service_id);
  await userEvent.type(within(obligationSection).getByLabelText("Mã nghĩa vụ"), obligation.code);
  await userEvent.type(within(obligationSection).getByLabelText("Đơn vị"), obligation.unit);
  const quantityInput = within(obligationSection).getByLabelText("Khối lượng định mức");
  fireEvent.change(quantityInput, { target: { value: "" } });
  fireEvent.submit(quantityInput.closest("form") as HTMLFormElement);

  expect(await screen.findByRole("alert")).toHaveTextContent("Khối lượng định mức phải là số ít nhất 0.0001");
  expect(calls.some((call) => call.url.endsWith("/contracts/obligations") && call.init?.method === "POST")).toBe(false);
});

test("a slower earlier contract detail does not replace the latest contract details", async () => {
  const otherContract = { ...contract, id: "7d97c8bd-6ed0-44e1-8865-bbb73c2a51b4", code: "CTR-2027-02" };
  const scopedObligation = { ...obligation, id: "46c36f2b-eec6-4b9b-884a-06c607d71f74", code: "SCOPED-B" };
  const lateObligation = { ...obligation, id: "56c36f2b-eec6-4b9b-884a-06c607d71f74", code: "LATE-A" };
  const lateTerms = deferred<Response>();
  const lateObligations = deferred<Response>();
  const lateSettlements = deferred<Response>();
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/contracts/customers")) return response([customer]);
    if (url.endsWith("/contracts/contracts")) return response([contract, otherContract]);
    if (url.endsWith("/contracts/obligations")) return response([obligation]);
    if (url.endsWith("/contracts/settlements")) return response([settlement]);
    if (url.includes(`/contracts/contracts/${contract.id}/terms`)) return lateTerms.promise;
    if (url.includes(`/contracts/obligations?contract_id=${contract.id}`)) return lateObligations.promise;
    if (url.includes(`/contracts/settlements?contract_id=${contract.id}`)) return lateSettlements.promise;
    if (url.includes(`/contracts/contracts/${otherContract.id}/terms`)) return response([term]);
    if (url.includes(`/contracts/obligations?contract_id=${otherContract.id}`)) return response([scopedObligation]);
    if (url.includes(`/contracts/settlements?contract_id=${otherContract.id}`)) return response([]);
    return response([]);
  }));
  renderPage();
  await screen.findByRole("option", { name: /CTR-2027-01/ });
  const selector = screen.getByLabelText("Hợp đồng đang thao tác");
  await userEvent.selectOptions(selector, contract.id);
  await userEvent.selectOptions(selector, otherContract.id);
  expect(await screen.findByText(/SCOPED-B/)).toBeInTheDocument();

  lateTerms.resolve(response([term]));
  lateObligations.resolve(response([lateObligation]));
  lateSettlements.resolve(response([settlement]));
  await waitFor(() => expect(screen.getByText(/SCOPED-B/)).toBeInTheDocument());
  expect(screen.queryByText(/LATE-A/)).not.toBeInTheDocument();
});

test("a slower earlier settlement detail does not replace the latest selection", async () => {
  const otherSettlement = { ...settlement, id: "ac845d95-ceeb-40d9-a0b6-773d341d2369", period_start: "2027-02-01" };
  const lateSettlement = deferred<Response>();
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.endsWith("/contracts/customers")) return response([customer]);
    if (url.endsWith("/contracts/contracts")) return response([contract]);
    if (url.endsWith("/contracts/obligations")) return response([obligation]);
    if (url.endsWith("/contracts/settlements") || url.includes("/contracts/settlements?")) return response([settlement, otherSettlement]);
    if (url.endsWith(`/contracts/settlements/${settlement.id}`)) return lateSettlement.promise;
    if (url.endsWith(`/contracts/settlements/${otherSettlement.id}`)) return response(otherSettlement);
    if (url.endsWith(`/contracts/contracts/${contract.id}/terms`)) return response([term]);
    return response([]);
  }));
  renderPage();
  await screen.findByRole("option", { name: /CTR-2027-01/ });
  await userEvent.selectOptions(screen.getByLabelText("Hợp đồng đang thao tác"), contract.id);
  const settlementSection = screen.getByRole("region", { name: "Đối soát khối lượng" });
  await userEvent.click(within(settlementSection).getByRole("button", { name: settlement.id }));
  await userEvent.click(within(settlementSection).getByRole("button", { name: otherSettlement.id }));
  expect(await screen.findByRole("heading", { name: `Kỳ ${otherSettlement.id}` })).toBeInTheDocument();

  lateSettlement.resolve(response(settlement));
  await waitFor(() => expect(screen.getByRole("heading", { name: `Kỳ ${otherSettlement.id}` })).toBeInTheDocument());
  expect(screen.queryByRole("heading", { name: `Kỳ ${settlement.id}` })).not.toBeInTheDocument();
});

test("settlement exposes revision, submits, confirms both sides, and reopens with reasons", async () => {
  const calls = mockContracts();
  renderPage();
  await screen.findByRole("option", { name: /CTR-2027-01/ });
  const contractsSection = screen.getByRole("region", { name: "Hợp đồng và phụ lục" });
  await userEvent.selectOptions(within(contractsSection).getByLabelText("Hợp đồng đang thao tác"), contract.id);
  const settlementSection = screen.getByRole("region", { name: "Đối soát khối lượng" });
  await userEvent.click(within(settlementSection).getByRole("button", { name: "Tạo kỳ đối soát" }));
  expect(await screen.findByText(/revision: 1/)).toBeInTheDocument();
  const panel = () => within(screen.getByRole("heading", { name: `Kỳ ${settlement.id}` }).closest("article") as HTMLElement);
  await userEvent.clear(panel().getByLabelText("Chấp nhận"));
  await userEvent.type(panel().getByLabelText("Chấp nhận"), "100");
  await userEvent.click(panel().getByRole("button", { name: "Lưu đối chiếu khối lượng" }));
  expect(await screen.findByRole("status")).toHaveTextContent("Đã lưu dòng đối soát");
  await userEvent.click(panel().getByRole("button", { name: "Nộp kỳ đối soát" }));
  expect(await screen.findByRole("status")).toHaveTextContent("submitted");
  await userEvent.selectOptions(panel().getByLabelText("Bên xác nhận"), "customer");
  await userEvent.click(panel().getByRole("button", { name: "Ghi xác nhận" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("confirmed"));
  await userEvent.selectOptions(panel().getByLabelText("Bên xác nhận"), "provider");
  await userEvent.click(panel().getByRole("button", { name: "Ghi xác nhận" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("confirmed"));
  await userEvent.type(panel().getByLabelText("Lý do mở lại kỳ"), "Cần cập nhật biên bản");
  await userEvent.click(panel().getByRole("button", { name: "Mở lại kỳ đối soát" }));
  await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("revision 2"));
  const submitCall = calls.find((call) => call.url.endsWith(`/contracts/settlements/${settlement.id}/submit`));
  const confirmationCalls = calls.filter((call) => call.url.endsWith(`/contracts/settlements/${settlement.id}/confirmations`));
  const reopenCall = calls.find((call) => call.url.endsWith(`/contracts/settlements/${settlement.id}/reopen`));
  const createCall = calls.find((call) => call.url.endsWith("/contracts/settlements") && call.init?.method === "POST");
  const linesCall = calls.find((call) => call.url.endsWith(`/contracts/settlements/${settlement.id}/lines`));
  expect(JSON.parse(String(createCall?.init?.body))).toMatchObject({ contract_id: contract.id });
  expect(JSON.parse(String(linesCall?.init?.body)).lines).toEqual([{
    occurrence_id: occurrence.id, accepted_qty: 100, reason: null,
  }]);
  expect(submitCall?.init?.method).toBe("POST");
  expect(confirmationCalls).toHaveLength(2);
  expect(confirmationCalls.map((call) => JSON.parse(String(call.init?.body)).side)).toEqual(["customer", "provider"]);
  expect(JSON.parse(String(confirmationCalls[1].init?.body))).toMatchObject({ side: "provider", decision: "confirm" });
  expect(JSON.parse(String(reopenCall?.init?.body))).toEqual({ reason: "Cần cập nhật biên bản" });
});
