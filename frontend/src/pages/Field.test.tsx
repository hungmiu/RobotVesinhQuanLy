import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";

import App from "../App";
import { AuthProvider } from "../auth";
import { FieldOfflineQueue } from "../lib/fieldOfflineQueue";

const packageBody = {
  site_id: "site-a",
  user_id: "worker-a",
  client_id: "device-a",
  generated_at: "2026-12-31T09:00:00Z",
  assignments: [{
    id: "assignment-a", order_id: "order-a", zone_id: "zone-a", ver: 3, state: "assigned",
    response_note: null, due_at: "2026-12-31T12:00:00Z", title: "Dọn sảnh chính",
  }],
};
const mockStorage = {
  values: new Map<string, string>(),
  getItem(key: string) { return this.values.get(key) ?? null; },
  setItem(key: string, value: string) { this.values.set(key, value); },
  removeItem(key: string) { this.values.delete(key); },
  clear() { this.values.clear(); },
};

function mockApi(options: {
  packageValue?: typeof packageBody;
  errors?: Record<string, { status: number; code: string; message: string }>;
  syncResults?: {
    op_id: string;
    state: "accepted" | "conflict" | "rejected" | "deferred";
    reason: string | null;
    current_ver: number | null;
    replayed: boolean;
    code?: string | null;
  }[][];
} = {}) {
  const calls: { url: string; init?: RequestInit }[] = [];
  let syncIndex = 0;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    if (url.endsWith("/auth/login")) {
      return { ok: true, status: 200, json: async () => ({
        token: "test-token", expires_at: "2099-01-01T00:00:00Z", site_ids: ["site-a"],
      }) } as Response;
    }
    if (url.endsWith("/auth/me")) {
      return { ok: true, status: 200, json: async () => ({ user_id: "worker-a", site_id: "site-a", roles: ["VS"],
        permissions: ["01.update_task", "04.upload_photo"], scoped_permissions: [], site_ids: ["site-a"] }) } as Response;
    }
    const failure = Object.entries(options.errors ?? {}).find(([suffix]) => url.endsWith(suffix))?.[1];
    if (failure) {
      const body = JSON.stringify({ code: failure.code, message: failure.message });
      return { ok: false, status: failure.status, json: async () => JSON.parse(body), text: async () => body } as Response;
    }
    const currentPackage = options.packageValue ?? packageBody;
    let body: unknown = currentPackage;
    if (url.endsWith("/offline/sync")) {
      const request = JSON.parse(String(init?.body)) as { client_id: string; operations: { op_id: string }[] };
      body = {
        client_id: request.client_id,
        results: options.syncResults?.[syncIndex++] ?? request.operations.map((operation) => ({
          op_id: operation.op_id, state: "accepted", reason: null, current_ver: 3, replayed: false,
        })),
      };
    }
    if (url.endsWith("/response")) {
      const request = JSON.parse(String(init?.body));
      body = { ...currentPackage.assignments[0], state: request.decision, ver: 4, response_note: request.reason };
    }
    return { ok: true, json: async () => body, text: async () => "" } as Response;
  }));
  return calls;
}

function renderField(userId = "worker-a") {
  return render(
    <MemoryRouter initialEntries={["/field"]}>
      <AuthProvider initialRole="VS" initialUserId={userId}><App /></AuthProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  window.sessionStorage.clear();
  Object.defineProperty(window, "localStorage", { configurable: true, value: mockStorage });
  mockStorage.clear();
  new FieldOfflineQueue(mockStorage).clear();
});
afterEach(() => vi.unstubAllGlobals());

test("route /field loads the worker's downloaded assignment and can accept it", async () => {
  const calls = mockApi();
  renderField();

  expect(await screen.findByRole("heading", { name: "Dọn sảnh chính" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Nhận việc" }));

  expect(await screen.findByLabelText("Mã QR khu vực")).toBeInTheDocument();
  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/assignments/assignment-a/response"))).toBe(true));
});

test("a business QR 403 keeps all offline drafts and their photo payloads", async () => {
  const acceptedPackage = {
    ...packageBody,
    assignments: [{ ...packageBody.assignments[0], state: "accepted" }],
  };
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(acceptedPackage);
  for (let index = 0; index < 5; index += 1) {
    queue.enqueue({
      op_id: `draft-${index}`, assignment_id: "assignment-a", base_ver: 3, kind: "evidence",
      payload: { content_base64: "private-photo" }, happened_at: "2026-12-31T09:00:00Z",
    });
  }
  mockApi({ packageValue: acceptedPackage, errors: {
    "/checkins": { status: 403, code: "qr_wrong_zone", message: "QR thuộc vùng khác." },
  } });
  renderField();

  await userEvent.type(await screen.findByLabelText("Mã QR khu vực"), "QR-WRONG");
  await userEvent.click(screen.getByRole("button", { name: "Xác nhận khu vực" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("QR thuộc vùng khác");
  expect(new FieldOfflineQueue(mockStorage).getSnapshot().operations).toHaveLength(5);
  expect(JSON.parse(mockStorage.getItem("vclean.field.offline.queue.v1") ?? "{}").operations[0].payload)
    .toEqual({ content_base64: "private-photo" });
});

test("direct QR check-in sends no client supplied event time", async () => {
  const acceptedPackage = {
    ...packageBody,
    assignments: [{ ...packageBody.assignments[0], state: "accepted" }],
  };
  const calls = mockApi({ packageValue: acceptedPackage });
  renderField();

  await userEvent.type(await screen.findByLabelText("Mã QR khu vực"), "QR-A");
  await userEvent.click(screen.getByRole("button", { name: "Xác nhận khu vực" }));

  const checkin = calls.find((call) => call.url.endsWith("/checkins"));
  expect(checkin).toBeDefined();
  expect(JSON.parse(String(checkin?.init?.body))).toEqual({ checkpoint_code: "QR-A" });
});

test("sync sends queued operations in happened_at order", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(packageBody);
  queue.enqueue({
    op_id: "later-checkin", assignment_id: "assignment-a", base_ver: 3, kind: "checkin",
    payload: { checkpoint_code: "QR-A" }, happened_at: "2026-12-31T09:02:00Z",
  });
  queue.enqueue({
    op_id: "earlier-evidence", assignment_id: "assignment-a", base_ver: 3, kind: "evidence",
    payload: { content_base64: "photo", content_type: "image/jpeg", evidence_kind: "after" },
    happened_at: "2026-12-31T09:01:00Z",
  });
  const calls = mockApi();
  renderField();

  await screen.findByRole("heading", { name: "Dọn sảnh chính" });
  await userEvent.click(screen.getByRole("button", { name: "Đồng bộ ngay" }));

  await waitFor(() => expect(calls.some((call) => call.url.endsWith("/offline/sync"))).toBe(true));
  const request = JSON.parse(String(calls.find((call) => call.url.endsWith("/offline/sync"))?.init?.body));
  expect(request.operations.map((operation: { op_id: string }) => operation.op_id))
    .toEqual(["earlier-evidence", "later-checkin"]);
});

test("a rejected sync draft keeps its payload and can be resent from the field page", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage({
    ...packageBody,
    assignments: [{ ...packageBody.assignments[0], state: "accepted" }],
  });
  queue.enqueue({
    op_id: "old-checkin", assignment_id: "assignment-a", base_ver: 3, kind: "checkin",
    payload: { checkpoint_code: "QR-A" }, happened_at: "2026-12-31T09:00:00Z",
  });
  mockApi({ syncResults: [
    [{ op_id: "old-checkin", state: "rejected", reason: "operation time predates package", current_ver: 4, replayed: false }],
    [{ op_id: "00000000-0000-4000-8000-0000000000ab", state: "accepted", reason: null, current_ver: 5, replayed: false }],
  ] });
  vi.spyOn(globalThis.crypto, "randomUUID").mockReturnValue("00000000-0000-4000-8000-0000000000ab");
  renderField();

  await screen.findByRole("heading", { name: "Dọn sảnh chính" });
  await userEvent.click(screen.getByRole("button", { name: "Đồng bộ ngay" }));
  expect(await screen.findByText("operation time predates package")).toBeInTheDocument();
  expect(new FieldOfflineQueue(mockStorage).getSnapshot().operations[0].payload).toEqual({ checkpoint_code: "QR-A" });

  await userEvent.click(screen.getByRole("button", { name: "Gửi lại" }));
  expect(new FieldOfflineQueue(mockStorage).pending()).toMatchObject([{
    op_id: "00000000-0000-4000-8000-0000000000ab", base_ver: 4, payload: { checkpoint_code: "QR-A" },
  }]);
  await userEvent.click(screen.getByRole("button", { name: "Đồng bộ ngay" }));

  await waitFor(() => expect(screen.getByText("Đã gửi")).toBeInTheDocument());
  vi.restoreAllMocks();
});

test("a new server login clears saved work from the previous session", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(packageBody);
  queue.enqueue({
    op_id: "worker-a-draft", assignment_id: "assignment-a", base_ver: 3, kind: "checkin",
    payload: { checkpoint_code: "PRIVATE-QR" }, happened_at: "2026-12-31T09:00:00Z",
  });
  mockApi({ errors: {
    "/offline/package": { status: 503, code: "dependency_unavailable", message: "offline" },
  } });
  render(
    <MemoryRouter initialEntries={["/field"]}>
      <AuthProvider><App /></AuthProvider>
    </MemoryRouter>,
  );

  await userEvent.type(screen.getByLabelText("Thông tin xác thực"), "dev-vs");
  await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));

  expect(await screen.findByText(/Không tải được gói việc/)).toBeInTheDocument();
  expect(screen.queryByText("PRIVATE-QR")).not.toBeInTheDocument();
  expect(new FieldOfflineQueue(mockStorage).getSnapshot()).toEqual({ package: null, operations: [] });
});

test("server login reads identity from /auth/me and clears offline data", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(packageBody);
  queue.enqueue({
    op_id: "same-user-draft", assignment_id: "assignment-a", base_ver: 3, kind: "checkin",
    payload: { checkpoint_code: "PRIVATE-QR" }, happened_at: "2026-12-31T09:00:00Z",
  });
  mockApi({ errors: {
    "/offline/package": { status: 503, code: "dependency_unavailable", message: "offline" },
  } });
  render(
    <MemoryRouter initialEntries={["/field"]}>
      <AuthProvider><App /></AuthProvider>
    </MemoryRouter>,
  );

  await userEvent.type(screen.getByLabelText("Thông tin xác thực"), "dev-vs");
  await userEvent.click(screen.getByRole("button", { name: "Đăng nhập" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("Không tải được gói việc");
  expect(new FieldOfflineQueue(mockStorage).getSnapshot()).toEqual({ package: null, operations: [] });
});

test("an access_revoked response clears the local offline queue", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(packageBody);
  queue.enqueue({
    op_id: "private-draft", assignment_id: "assignment-a", base_ver: 3, kind: "evidence",
    payload: { content_base64: "private-photo" }, happened_at: "2026-12-31T09:00:00Z",
  });
  mockApi({ errors: {
    "/offline/package": { status: 403, code: "access_revoked", message: "Quyền đã bị thu hồi." },
  } });
  renderField();

  expect(await screen.findByRole("alert")).toHaveTextContent("đã được xóa");
  expect(new FieldOfflineQueue(mockStorage).getSnapshot()).toEqual({ package: null, operations: [] });
});

test("an access_revoked sync result clears retained sensitive payloads", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(packageBody);
  queue.enqueue({
    op_id: "revoked-photo", assignment_id: "assignment-a", base_ver: 3, kind: "evidence",
    payload: { content_base64: "private-photo" }, happened_at: "2026-12-31T09:00:00Z",
  });
  mockApi({ syncResults: [[{
    op_id: "revoked-photo", state: "rejected", reason: "grant expired", current_ver: null,
    replayed: false, code: "access_revoked",
  }]] });
  renderField();

  const syncButton = await screen.findByRole("button", { name: /ngay/i });
  await userEvent.click(syncButton);

  await waitFor(() => {
    const saved = new FieldOfflineQueue(mockStorage).getSnapshot();
    expect(saved.operations[0].payload).toEqual({});
    expect(saved.package).toBeNull();
  });
});

test("an assignment_reassigned sync result rejects only that draft and retains both payloads", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage({
    ...packageBody,
    assignments: [
      packageBody.assignments[0],
      { ...packageBody.assignments[0], id: "assignment-b", title: "Dọn hành lang" },
    ],
  });
  queue.enqueue({
    op_id: "reassigned-photo", assignment_id: "assignment-a", base_ver: 3, kind: "evidence",
    payload: { content_base64: "photo-a", content_type: "image/jpeg", evidence_kind: "after" },
    happened_at: "2026-12-31T09:00:00Z",
  });
  queue.enqueue({
    op_id: "other-task-photo", assignment_id: "assignment-b", base_ver: 3, kind: "evidence",
    payload: { content_base64: "photo-b", content_type: "image/jpeg", evidence_kind: "after" },
    happened_at: "2026-12-31T09:01:00Z",
  });
  const clearSensitiveData = vi.spyOn(FieldOfflineQueue.prototype, "clearSensitiveData");
  mockApi({ syncResults: [[
    {
      op_id: "reassigned-photo", state: "rejected", reason: "assignment was reassigned", current_ver: 4,
      replayed: false, code: "assignment_reassigned",
    },
    {
      op_id: "other-task-photo", state: "deferred", reason: "provider unavailable", current_ver: null,
      replayed: false, code: "dependency_unavailable",
    },
  ]] });
  renderField();

  await screen.findByRole("heading", { name: "Dọn sảnh chính" });
  await userEvent.click(screen.getByRole("button", { name: "Đồng bộ ngay" }));

  expect(await screen.findByText("assignment was reassigned")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Gửi lại" })).toBeInTheDocument();
  expect(clearSensitiveData).not.toHaveBeenCalled();
  expect(new FieldOfflineQueue(mockStorage).getSnapshot().operations).toMatchObject([
    { op_id: "reassigned-photo", status: "rejected", payload: { content_base64: "photo-a" } },
    { op_id: "other-task-photo", status: "pending", payload: { content_base64: "photo-b" } },
  ]);
});

test("an expired session logs out and clears saved field data", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(packageBody);
  queue.enqueue({
    op_id: "expired-session-draft", assignment_id: "assignment-a", base_ver: 3, kind: "checkin",
    payload: { checkpoint_code: "QR-A" }, happened_at: "2026-12-31T09:00:00Z",
  });
  mockApi({ errors: {
    "/offline/package": { status: 401, code: "session_expired", message: "Session expired." },
  } });
  renderField();

  expect(await screen.findByRole("heading", { name: "Đăng nhập V-CLEAN" })).toBeInTheDocument();
  expect(new FieldOfflineQueue(mockStorage).getSnapshot()).toEqual({ package: null, operations: [] });
});

test("logout clears the offline queue before another user can sign in", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(packageBody);
  queue.enqueue({
    op_id: "logout-private-draft", assignment_id: "assignment-a", base_ver: 3, kind: "evidence",
    payload: { content_base64: "private-photo" }, happened_at: "2026-12-31T09:00:00Z",
  });
  mockApi();
  renderField();

  await screen.findByRole("heading", { name: "Dọn sảnh chính" });
  await userEvent.click(screen.getByRole("button", { name: "Đăng xuất" }));
  expect(await screen.findByRole("heading", { name: "Đăng nhập V-CLEAN" })).toBeInTheDocument();
  expect(new FieldOfflineQueue(mockStorage).getSnapshot()).toEqual({ package: null, operations: [] });
});

test("a package belonging to a different session user is cleared before an offline fallback renders", async () => {
  const queue = new FieldOfflineQueue(mockStorage);
  queue.installPackage(packageBody);
  queue.enqueue({
    op_id: "other-user-draft", assignment_id: "assignment-a", base_ver: 3, kind: "checkin",
    payload: { checkpoint_code: "QR-A" }, happened_at: "2026-12-31T09:00:00Z",
  });
  mockApi({ errors: {
    "/offline/package": { status: 503, code: "dependency_unavailable", message: "Try again." },
  } });
  renderField("worker-b");

  await screen.findByText(/Không tải được gói việc/);
  expect(screen.queryByRole("heading", { name: "Dọn sảnh chính" })).not.toBeInTheDocument();
  expect(new FieldOfflineQueue(mockStorage).getSnapshot()).toEqual({ package: null, operations: [] });
});
