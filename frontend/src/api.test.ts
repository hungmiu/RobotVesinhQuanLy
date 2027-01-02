import { createElement } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { api, apiErrorFromResponse, apiErrorMessage, SESSION_EXPIRED_EVENT } from "./api";
import { AuthProvider, useAuth } from "./auth";
import { FieldOfflineQueue } from "./lib/fieldOfflineQueue";

const storage = {
  values: new Map<string, string>(),
  getItem(key: string) { return this.values.get(key) ?? null; },
  setItem(key: string, value: string) { this.values.set(key, value); },
  removeItem(key: string) { this.values.delete(key); },
};

function saveSession(siteId = "site-a") {
  window.sessionStorage.setItem("vclean.auth-session", JSON.stringify({
    token: "secret-token-for-test", expires_at: "2099-01-01T00:00:00Z", site_ids: [siteId], site_id: siteId,
  }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  storage.values.clear();
  window.sessionStorage.clear();
  vi.restoreAllMocks();
});

test("parses structured error codes and Vietnamese messages from FastAPI detail bodies", () => {
  const error = apiErrorFromResponse(403, JSON.stringify({
    detail: { code: "scope_denied", message: "Không có quyền tại cơ sở này." },
  }));

  expect(error.status).toBe(403);
  expect(error.code).toBe("scope_denied");
  expect(error.message).toBe("Không có quyền tại cơ sở này.");
});

test("flattens FastAPI validation arrays with their field locations", () => {
  const error = apiErrorFromResponse(422, JSON.stringify({ detail: [
    { loc: ["body", "qty"], msg: "Input should be a valid number", type: "float_parsing" },
    { loc: ["body", "cadence", "duration_minutes"], msg: "Field required", type: "missing" },
  ] }));

  expect(error.message).toBe("qty: Input should be a valid number; cadence.duration_minutes: Field required");
  expect(error.message).not.toContain("\"loc\"");
});

test("api attaches the server token and selected site without role headers", async () => {
  saveSession("site-selected");
  const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, status: 200, json: async () => ({ ok: true }) }) as Response);
  vi.stubGlobal("fetch", fetchMock);

  await api("/cleaning/orders", { headers: { "X-Role": "QL", "X-User-Id": "untrusted" } });

  const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  const headers = new Headers(init?.headers);
  expect(headers.get("Authorization")).toBe("Bearer secret-token-for-test");
  expect(headers.get("X-Site-Id")).toBe("site-selected");
  expect(headers.has("X-Role")).toBe(false);
  expect(headers.has("X-User-Id")).toBe(false);
});

test("api does not print session tokens", async () => {
  saveSession();
  const fetchMock = vi.fn(async (..._args: unknown[]) => ({ ok: true, status: 200, json: async () => ({ ok: true }) }) as Response);
  vi.stubGlobal("fetch", fetchMock);
  const log = vi.spyOn(console, "log").mockImplementation(() => undefined);
  const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  const error = vi.spyOn(console, "error").mockImplementation(() => undefined);

  await api("/cleaning/orders");

  expect(`${log.mock.calls}${warn.mock.calls}${error.mock.calls}`).not.toContain("secret-token-for-test");
});

test("any API 401 clears saved field data and the auth session", async () => {
  Object.defineProperty(window, "localStorage", { configurable: true, value: storage });
  saveSession();
  const queue = new FieldOfflineQueue(storage);
  queue.installPackage({
    site_id: "site-a", user_id: "worker-a", client_id: "device-a", generated_at: "2026-12-31T09:00:00Z",
    assignments: [{
      id: "assignment-a", order_id: "order-a", zone_id: "zone-a", ver: 1, state: "assigned",
      response_note: null, due_at: null, title: "Sảnh",
    }],
  });
  queue.enqueue({
    op_id: "private-draft", assignment_id: "assignment-a", base_ver: 1, kind: "checkin",
    payload: { checkpoint_code: "PRIVATE-QR" }, happened_at: "2026-12-31T09:00:00Z",
  });
  vi.stubGlobal("fetch", vi.fn(async () => ({
    ok: false, status: 401, text: async () => JSON.stringify({ detail: "expired" }),
  } as Response)));

  function Probe() {
    const { role, session } = useAuth();
    return createElement("div", null,
      createElement("span", null, role ?? session?.site_id ?? "logged-out"),
      createElement("button", { onClick: () => { void api("/some-other-module").catch(() => undefined); } }, "Call API"),
    );
  }

  render(createElement(AuthProvider, { children: createElement(Probe) }));
  fireEvent.click(screen.getByRole("button", { name: "Call API" }));

  expect(await screen.findByText("logged-out")).toBeInTheDocument();
  expect(window.sessionStorage.getItem("vclean.auth-session")).toBeNull();
  expect(new FieldOfflineQueue(storage).getSnapshot()).toEqual({ package: null, operations: [] });
});

test("a write 403 refreshes the effective permissions from /auth/me", async () => {
  saveSession();
  let meCalls = 0;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).endsWith("/auth/me")) {
      meCalls += 1;
      return { ok: true, status: 200, json: async () => ({ user_id: "user-a", site_id: "site-a", roles: ["QL"],
        permissions: ["05.approve_obligation"], scoped_permissions: [], site_ids: ["site-a"] }) } as Response;
    }
    return { ok: false, status: 403, text: async () => JSON.stringify({ detail: "policy changed" }) } as Response;
  }));

  function Probe() {
    const { permissions } = useAuth();
    return createElement("div", null,
      createElement("span", null, permissions.join(",") || "no-permissions"),
      createElement("button", { onClick: () => { void api("/contracts/obligations/one/approve", { method: "POST" }).catch(() => undefined); } }, "Approve"),
    );
  }

  render(createElement(AuthProvider, { children: createElement(Probe), initialRole: "QL", initialPermissions: ["old.permission"] }));
  fireEvent.click(screen.getByRole("button", { name: "Approve" }));

  expect(await screen.findByText("05.approve_obligation")).toBeInTheDocument();
  expect(meCalls).toBe(1);
});

test.each(["/auth/login", "/auth/logout"])("a 401 from POST %s preserves session and offline queue", async (path) => {
  Object.defineProperty(window, "localStorage", { configurable: true, value: storage });
  saveSession();
  const queue = new FieldOfflineQueue(storage);
  queue.installPackage({
    site_id: "site-a", user_id: "worker-a", client_id: "device-a", generated_at: "2026-12-31T09:00:00Z",
    assignments: [{ id: "assignment-a", order_id: "order-a", zone_id: "zone-a", ver: 1,
      state: "assigned", response_note: null, due_at: null, title: "Sảnh" }],
  });
  queue.enqueue({ op_id: "private-draft", assignment_id: "assignment-a", base_ver: 1, kind: "checkin",
    payload: { checkpoint_code: "PRIVATE-QR" }, happened_at: "2026-12-31T09:00:00Z" });
  const before = queue.getSnapshot();
  vi.stubGlobal("fetch", vi.fn(async () => ({
    ok: false, status: 401, text: async () => JSON.stringify({ detail: "Invalid credentials" }),
  } as Response)));
  const expired = vi.fn();
  window.addEventListener(SESSION_EXPIRED_EVENT, expired);
  try {
    let thrown: unknown;
    try { await api(path, { method: "POST", body: JSON.stringify({ credential: "wrong" }) }); }
    catch (error) { thrown = error; }
    expect(thrown).toMatchObject({ status: 401 });
    if (path === "/auth/login") {
      expect(apiErrorMessage(thrown, "fallback")).toContain("Sai thông tin đăng nhập");
    }
    expect(window.sessionStorage.getItem("vclean.auth-session")).not.toBeNull();
    expect(new FieldOfflineQueue(storage).getSnapshot()).toEqual(before);
    expect(expired).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
  }
});
