import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, vi } from "vitest";

import App from "./App";
import { api, PERMISSIONS_STALE_EVENT } from "./api";
import { AuthProvider, useAuth } from "./auth";

const contractA = "a1000000-0000-4000-8000-000000000001";
const contractB = "b1000000-0000-4000-8000-000000000002";

function response(body: unknown, status = 200): Response {
  return { ok: status >= 200 && status < 300, status, json: async () => body, text: async () => JSON.stringify(body) } as Response;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function saveSession(siteIds = ["site-a", "site-b"]) {
  window.sessionStorage.setItem("vclean.auth-session", JSON.stringify({ token: "auth-test-token",
    expires_at: "2099-01-01T00:00:00Z", site_ids: siteIds, site_id: "site-a" }));
}

beforeEach(() => { window.sessionStorage.clear(); saveSession(); });
afterEach(() => { vi.unstubAllGlobals(); window.sessionStorage.clear(); });

test("loads /auth/me scoped permissions and writes the current site list back to session storage", async () => {
  const fetchMock = vi.fn(async () => response({
    user_id: "customer-a", site_id: "site-a", roles: ["KH"], permissions: [],
    scoped_permissions: [{ permission: "05.respond_sign", scope_kind: "contract", scope_id: contractA }],
    site_ids: ["site-a"],
  }));
  vi.stubGlobal("fetch", fetchMock);

  function Probe() {
    const { can, scopedPermissions } = useAuth();
    return <div>
      <p>has scoped row: {String(scopedPermissions.some((entry) => entry.permission === "05.respond_sign"))}</p>
      <p>any scope: {String(can("05.respond_sign"))}</p>
      <p>matching resource: {String(can("05.respond_sign", { kind: "contract", id: contractA }))}</p>
      <p>other resource: {String(can("05.respond_sign", { kind: "contract", id: contractB }))}</p>
    </div>;
  }

  render(<AuthProvider><Probe /></AuthProvider>);
  expect(await screen.findByText("matching resource: true")).toBeInTheDocument();
  expect(screen.getByText("has scoped row: true")).toBeInTheDocument();
  expect(screen.getByText("any scope: true")).toBeInTheDocument();
  expect(screen.getByText("other resource: false")).toBeInTheDocument();
  expect(fetchMock).toHaveBeenCalledWith("/api/auth/me", expect.anything());
  expect(JSON.parse(window.sessionStorage.getItem("vclean.auth-session") ?? "{}")).toMatchObject({
    site_id: "site-a", site_ids: ["site-a"],
  });
});

test("a delayed older /auth/me response cannot overwrite the latest refresh", async () => {
  const oldResponse = deferred<Response>();
  let meCalls = 0;
  vi.stubGlobal("fetch", vi.fn(async () => {
    meCalls += 1;
    return meCalls === 1 ? oldResponse.promise : response({ user_id: "user-a", site_id: "site-a", roles: ["QL"],
      permissions: ["new.permission"], scoped_permissions: [], site_ids: ["site-a", "site-b"] });
  }));

  function Probe() {
    const { permissions } = useAuth();
    return <p>{permissions.join(",") || "no-permissions"}</p>;
  }

  render(<AuthProvider><Probe /></AuthProvider>);
  await waitFor(() => expect(meCalls).toBe(1));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_STALE_EVENT)));
  expect(await screen.findByText("new.permission")).toBeInTheDocument();
  oldResponse.resolve(response({ user_id: "user-a", site_id: "site-a", roles: ["KH"],
    permissions: ["old.permission"], scoped_permissions: [], site_ids: ["site-a", "site-b"] }));
  await waitFor(() => expect(screen.getByText("new.permission")).toBeInTheDocument());
  expect(screen.queryByText("old.permission")).not.toBeInTheDocument();
});

test("A to B to A site switching ignores the first delayed A response", async () => {
  const oldA = deferred<Response>();
  let meCalls = 0;
  vi.stubGlobal("fetch", vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
    meCalls += 1;
    const siteId = new Headers(init?.headers).get("X-Site-Id");
    if (meCalls === 1) return oldA.promise;
    const permission = meCalls === 2 ? "site-b.permission" : "latest-a.permission";
    return response({ user_id: "user-a", site_id: siteId, roles: ["QL"], permissions: [permission],
      scoped_permissions: [], site_ids: ["site-a", "site-b"] });
  }));

  function Probe() {
    const { permissions, setSiteId } = useAuth();
    return <div><p>{permissions.join(",") || "no-permissions"}</p>
      <button type="button" onClick={() => setSiteId("site-b")}>Select B</button>
      <button type="button" onClick={() => setSiteId("site-a")}>Select A</button>
    </div>;
  }

  render(<AuthProvider><Probe /></AuthProvider>);
  await waitFor(() => expect(meCalls).toBe(1));
  fireEvent.click(screen.getByRole("button", { name: "Select B" }));
  expect(await screen.findByText("site-b.permission")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Select A" }));
  expect(await screen.findByText("latest-a.permission")).toBeInTheDocument();
  oldA.resolve(response({ user_id: "user-a", site_id: "site-a", roles: ["KH"], permissions: ["old-a.permission"],
    scoped_permissions: [], site_ids: ["site-a", "site-b"] }));
  await waitFor(() => expect(screen.getByText("latest-a.permission")).toBeInTheDocument());
  expect(screen.queryByText("old-a.permission")).not.toBeInTheDocument();
});

test("failed /auth/me clears permissions and gives the user a working retry", async () => {
  let meCalls = 0;
  vi.stubGlobal("fetch", vi.fn(async () => {
    meCalls += 1;
    return meCalls === 1 ? response({ detail: "auth backend unavailable" }, 503)
      : response({ user_id: "user-a", site_id: "site-a", roles: ["QL"], permissions: ["01.approve_schedule"],
        scoped_permissions: [], site_ids: ["site-a"] });
  }));

  render(<MemoryRouter><AuthProvider initialPermissions={["stale.permission"]}><App /></AuthProvider></MemoryRouter>);
  expect(await screen.findByRole("heading", { name: "Không thể tải quyền" })).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("auth backend unavailable");
  await screen.findByRole("button", { name: "Thử lại" });
  fireEvent.click(screen.getByRole("button", { name: "Thử lại" }));
  expect(await screen.findByRole("link", { name: /01 Dịch vụ vệ sinh/ })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Không thể tải quyền" })).not.toBeInTheDocument();
  expect(meCalls).toBe(2);
});

test("a site mismatch in /auth/me clears previously cached permissions", async () => {
  saveSession(["site-a"]);
  vi.stubGlobal("fetch", vi.fn(async () => response({ user_id: "user-a", site_id: "site-b", roles: ["QL"],
    permissions: ["stale.permission"], scoped_permissions: [], site_ids: ["site-a"] })));

  function Probe() {
    const { can, authError } = useAuth();
    return <div><p>stale permission: {String(can("stale.permission"))}</p><p role="alert">{authError}</p></div>;
  }

  render(<AuthProvider initialPermissions={["stale.permission"]}><Probe /></AuthProvider>);
  expect(await screen.findByText("stale permission: false")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("danh tính hoặc quyền không hợp lệ");
});

test("GET 403 and /auth/me 403 do not start a permission refresh loop", async () => {
  let meCalls = 0;
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL) => {
    if (String(input).endsWith("/auth/me")) {
      meCalls += 1;
      return response({ detail: "site revoked" }, 403);
    }
    return response({ detail: "read denied" }, 403);
  }));

  function Probe() {
    return <button type="button" onClick={() => { void api("/contracts/contracts").catch(() => undefined); }}>GET denied</button>;
  }

  render(<AuthProvider><Probe /></AuthProvider>);
  await waitFor(() => expect(meCalls).toBe(1));
  fireEvent.click(screen.getByRole("button", { name: "GET denied" }));
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  expect(meCalls).toBe(1);
});
