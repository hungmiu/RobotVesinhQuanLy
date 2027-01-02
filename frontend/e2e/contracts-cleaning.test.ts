import { test, expect } from "vitest";

type LoginResult = { token: string; expires_at: string; site_ids: string[] };
type ContractResult = { id: string; customer_id: string; code: string };
type TermResult = { id: string; contract_id: string; state: string };
type ZoneVersion = { id: string; zone_id: string; valid_from: string; valid_to: string | null };
type Order = { id: string; zone_id: string; state: string; start_at: string };
type ScheduleResult = { created: number; conflicts: string[]; occurrences: { id: string; slot_at: string }[] };

const baseUrl = process.env.E2E_BASE_URL?.replace(/\/+$/, "");
const credentialPrefix = process.env.E2E_CREDENTIAL_PREFIX;
const zoneId = process.env.E2E_ZONE_ID;
const serviceId = process.env.E2E_SERVICE_ID;
const fileId = process.env.E2E_FILE_ID;
const termApproverCredential = process.env.E2E_TERM_APPROVER_CREDENTIAL;

async function request<T>(path: string, options: {
  token?: string; siteId?: string; body?: unknown; method?: string;
} = {}): Promise<{ status: number; data: T }> {
  const headers = new Headers();
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  if (options.token) headers.set("Authorization", `Bearer ${options.token}`);
  if (options.siteId) headers.set("X-Site-Id", options.siteId);
  const response = await fetch(`${baseUrl}/api${path}`, {
    method: options.method ?? (options.body === undefined ? "GET" : "POST"),
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  const raw = await response.text();
  let data: unknown = null;
  try { data = raw ? JSON.parse(raw) : null; } catch { data = raw; }
  return { status: response.status, data: data as T };
}

async function login(credential: string): Promise<LoginResult> {
  const result = await request<LoginResult>("/auth/login", { body: { credential } });
  expect(result.status, "dev credential should authenticate").toBe(200);
  expect(result.data.token).toBeTruthy();
  return result.data;
}

function utcDay(offset: number): string {
  const date = new Date(Date.now() + offset * 86_400_000);
  return date.toISOString().slice(0, 10);
}

function uniqueCode(prefix: string): string {
  return `${prefix}-${Date.now()}-${crypto.randomUUID().slice(0, 8)}`;
}

test.skipIf(!baseUrl || !credentialPrefix || !zoneId || !serviceId || !fileId || !termApproverCredential)(
  "dev e2e: contract obligation publishes a cleaning order", async () => {
  if (!baseUrl || !credentialPrefix || !zoneId || !serviceId || !fileId || !termApproverCredential) return;
  const maker = await login(`${credentialPrefix}:dev-hd`);
  const reviewer = await login(`${credentialPrefix}:dev-ql`);
  const termApprover = await login(termApproverCredential);
  const siteId = maker.site_ids[0];
  expect(siteId, "dev-hd must have a site grant").toBeTruthy();
  expect(reviewer.site_ids).toContain(siteId);
  expect(termApprover.site_ids).toContain(siteId);

  const customerResult = await request<{ id: string }>("/contracts/customers", {
    token: maker.token, siteId, body: { code: uniqueCode("E2E-CUS"), name: "Khách hàng kiểm thử e2e" },
  });
  expect(customerResult.status, JSON.stringify(customerResult.data)).toBe(201);
  const start = utcDay(0);
  const end = utcDay(180);
  const contractResult = await request<ContractResult>("/contracts/contracts", {
    token: maker.token, siteId,
    body: { customer_id: customerResult.data.id, code: uniqueCode("E2E-CTR"), start, end, site_ids: [siteId] },
  });
  expect(contractResult.status, JSON.stringify(contractResult.data)).toBe(201);

  const termResult = await request<TermResult>(`/contracts/contracts/${contractResult.data.id}/terms`, {
    token: maker.token, siteId,
    body: { file_id: fileId, valid_from: new Date().toISOString(), valid_to: null },
  });
  expect(termResult.status, JSON.stringify(termResult.data)).toBe(201);
  const termDecision = await request<TermResult>(
    `/contracts/contracts/${contractResult.data.id}/terms/${termResult.data.id}/approve`,
    { token: termApprover.token, siteId, method: "POST" },
  );
  expect(termDecision.status, JSON.stringify(termDecision.data)).toBe(200);

  const versionsResult = await request<ZoneVersion[]>(`/cleaning/zones/${zoneId}/versions`, { token: maker.token, siteId });
  expect(versionsResult.status, JSON.stringify(versionsResult.data)).toBe(200);
  const zoneVersion = versionsResult.data.find((version) => Date.parse(version.valid_from) <= Date.now()
    && (!version.valid_to || Date.parse(version.valid_to) > Date.now()));
  expect(zoneVersion, "E2E_ZONE_ID must have an active zone version").toBeDefined();
  if (!zoneVersion) throw new Error("E2E_ZONE_ID must have an active zone version.");

  const obligationResult = await request<{ id: string }>("/contracts/obligations", {
    token: maker.token, siteId, body: {
      term_id: termResult.data.id, zone_version_id: zoneVersion.id, service_id: serviceId,
      code: uniqueCode("E2E-OBL"), unit: "m2", qty: 1,
      cadence: { freq: "daily", times: ["12:00:00"], duration_minutes: 60, weekdays: [] }, criteria: {},
    },
  });
  expect(obligationResult.status, JSON.stringify(obligationResult.data)).toBe(201);
  const obligationDecision = await request<{ id: string }>(`/contracts/obligations/${obligationResult.data.id}/approve`, {
    token: reviewer.token, siteId, method: "POST",
  });
  expect(obligationDecision.status, JSON.stringify(obligationDecision.data)).toBe(200);

  const firstDay = utcDay(1);
  const schedule = await request<ScheduleResult>(`/contracts/contracts/${contractResult.data.id}/occurrences`, {
    token: maker.token, siteId, body: { first_day: firstDay, last_day: firstDay },
  });
  expect(schedule.status, JSON.stringify(schedule.data)).toBe(200);
  expect(schedule.data.created).toBeGreaterThan(0);
  const orders = await request<Order[]>("/cleaning/orders", { token: maker.token, siteId });
  expect(orders.status, JSON.stringify(orders.data)).toBe(200);
  const occurrenceStarts = new Set(schedule.data.occurrences.map((row) => new Date(row.slot_at).toISOString()));
  expect(orders.data.some((order) => order.zone_id === zoneId
    && occurrenceStarts.has(new Date(order.start_at).toISOString()))).toBe(true);
  },
);
