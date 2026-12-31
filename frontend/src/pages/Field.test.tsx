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

function mockApi() {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    let body: unknown = packageBody;
    if (url.endsWith("/response")) {
      const request = JSON.parse(String(init?.body));
      body = { ...packageBody.assignments[0], state: request.decision, ver: 4, response_note: request.reason };
    }
    return { ok: true, json: async () => body, text: async () => "" } as Response;
  }));
  return calls;
}

function renderField() {
  return render(
    <MemoryRouter initialEntries={["/field"]}>
      <AuthProvider initialRole="VS"><App /></AuthProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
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
