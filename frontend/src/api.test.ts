import { createElement } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { api, apiErrorFromResponse } from "./api";
import { AuthProvider, useAuth } from "./auth";
import { FieldOfflineQueue } from "./lib/fieldOfflineQueue";

const storage = {
  values: new Map<string, string>(),
  getItem(key: string) { return this.values.get(key) ?? null; },
  setItem(key: string, value: string) { this.values.set(key, value); },
  removeItem(key: string) { this.values.delete(key); },
};

afterEach(() => {
  vi.unstubAllGlobals();
  storage.values.clear();
});

test("parses structured field error codes from FastAPI detail bodies", () => {
  const error = apiErrorFromResponse(403, JSON.stringify({
    detail: { code: "qr_wrong_zone", message: "QR thuộc vùng khác." },
  }));

  expect(error.status).toBe(403);
  expect(error.code).toBe("qr_wrong_zone");
  expect(error.message).toBe("QR thuộc vùng khác.");
});

test("any API 401 clears saved field data and ends the shared session", async () => {
  Object.defineProperty(window, "localStorage", { configurable: true, value: storage });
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
    const { role } = useAuth();
    return createElement("div", null,
      createElement("span", null, role ?? "logged-out"),
      createElement("button", { onClick: () => { void api("/some-other-module").catch(() => undefined); } }, "Call API"),
    );
  }

  render(createElement(AuthProvider, {
    initialRole: "VS", initialUserId: "worker-a", children: createElement(Probe),
  }));
  fireEvent.click(screen.getByRole("button", { name: "Call API" }));

  expect(await screen.findByText("logged-out")).toBeInTheDocument();
  expect(new FieldOfflineQueue(storage).getSnapshot()).toEqual({ package: null, operations: [] });
});
