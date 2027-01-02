import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";

import { api, apiErrorMessage } from "../api";
import { useAuth } from "../auth";

type Order = {
  id: string; zone_id: string; source: string; state: string; start_at: string; due_at: string;
  plan_id: string | null; assignees: string[]; required_evidence: number; pending_receiver: string | null; ver: number;
};
type Item = { id: string; order_id: string; mandatory: boolean; progress: number; ver: number; rework_open: boolean; evidence_count: number };
type Progress = { order_id: string; progress: number };
type Plan = { id: string; zone_id: string; owner_id: string; state: string; approver_id: string | null; first_day: string; last_day: string };
type ZoneVersion = { id: string; zone_id: string; name: string; area_m2: number; surface: string; valid_from: string; valid_to: string | null; hours: [string, string][] };
type HandoverResult = { order: Order; pending: boolean; notify_manager: boolean };

const orderStates = ["pending_verification", "new", "assigned", "in_progress", "awaiting_inspection", "rework", "closed", "cancelled"];
const stateLabels: Record<string, string> = {
  pending_verification: "Chờ xác minh", new: "Mới", assigned: "Đã phân công", in_progress: "Đang thực hiện",
  awaiting_inspection: "Chờ nghiệm thu", rework: "Làm lại", closed: "Đã đóng", cancelled: "Đã hủy",
  draft: "Bản nháp", approved: "Đã duyệt", published: "Đã công bố",
};
const stateLabel = (state: string) => stateLabels[state] ?? state;
const weekdays = ["Thứ hai", "Thứ ba", "Thứ tư", "Thứ năm", "Thứ sáu", "Thứ bảy", "Chủ nhật"];
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function dateInput(daysFromNow = 0): string {
  const value = new Date(Date.now() + daysFromNow * 86_400_000);
  return new Date(value.getTime() - value.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function validUuid(value: string, label: string): string {
  const trimmed = value.trim();
  if (!uuidPattern.test(trimmed)) throw new Error(`${label} phải là UUID hợp lệ.`);
  return trimmed;
}

function parseUuidList(value: string, label: string): string[] {
  const result = value.split(/[\s,;]+/).filter(Boolean).map((item) => validUuid(item, label));
  if (!result.length) throw new Error(`Nhập ít nhất một ${label.toLowerCase()}.`);
  return [...new Set(result)];
}

function parseTimes(value: string): string[] {
  const times = value.split(/[\s,;]+/).filter(Boolean);
  if (!times.length || times.some((time) => !/^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(time))) {
    throw new Error("Giờ thực hiện dùng định dạng HH:MM và phân cách bằng dấu phẩy.");
  }
  return times.map((time) => time.length === 5 ? `${time}:00` : time);
}

function displayError(error: unknown, fallback: string): string {
  return apiErrorMessage(error, fallback);
}

export default function Cleaning() {
  const { userId, can } = useAuth();
  const [orders, setOrders] = useState<Order[]>([]);
  const [handoverGroups, setHandoverGroups] = useState<Record<string, Order[]>>({});
  const [loading, setLoading] = useState(true);
  const [detailLoading, setDetailLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [stateFilter, setStateFilter] = useState("all");
  const [page, setPage] = useState(0);
  const [selectedId, setSelectedId] = useState("");
  const [selectedOrder, setSelectedOrder] = useState<Order | null>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [progress, setProgress] = useState<Progress | null>(null);
  const orderRequestId = useRef(0);
  const [numericErrors, setNumericErrors] = useState({ area: "", duration: "", evidenceCount: "" });

  const [zoneId, setZoneId] = useState("");
  const [zoneVersions, setZoneVersions] = useState<ZoneVersion[]>([]);
  const [zoneName, setZoneName] = useState("");
  const [area, setArea] = useState("");
  const [surface, setSurface] = useState("");
  const [zoneValidFrom, setZoneValidFrom] = useState(dateInput());
  const [zoneValidTo, setZoneValidTo] = useState("");

  const [frequency, setFrequency] = useState<"daily" | "weekly">("daily");
  const [planTimes, setPlanTimes] = useState("06:00");
  const [planDuration, setPlanDuration] = useState("60");
  const [planDays, setPlanDays] = useState("0,1,2,3,4,5,6");
  const [firstDay, setFirstDay] = useState(dateInput().slice(0, 10));
  const [lastDay, setLastDay] = useState(dateInput(7).slice(0, 10));
  const [plan, setPlan] = useState<Plan | null>(null);
  const [publishResult, setPublishResult] = useState<{ created: number; skipped: number; conflicts: string[] } | null>(null);

  const [orderStart, setOrderStart] = useState(dateInput());
  const [orderDue, setOrderDue] = useState(dateInput(1));
  const [requiredEvidence, setRequiredEvidence] = useState("0");
  const [complaintZone, setComplaintZone] = useState("");
  const [assigneeIds, setAssigneeIds] = useState("");
  const [receiverId, setReceiverId] = useState("");
  const [newItemMandatory, setNewItemMandatory] = useState(true);
  const [progressValues, setProgressValues] = useState<Record<string, string>>({});
  const [inspectionAccepted, setInspectionAccepted] = useState(true);
  const [reworkItemIds, setReworkItemIds] = useState("");

  function validateNumber(field: keyof typeof numericErrors, value: string, label: string, min: number, max: number | null, integer = false): number | null {
    const parsed = Number(value);
    if (!value.trim() || !Number.isFinite(parsed) || parsed < min || (max !== null && parsed > max) || (integer && !Number.isInteger(parsed))) {
      const range = max === null ? `ít nhất ${min}` : `từ ${min} đến ${max}`;
      setNumericErrors((current) => ({ ...current, [field]: `${label} phải là số ${integer ? "nguyên " : ""}${range}.` }));
      return null;
    }
    setNumericErrors((current) => ({ ...current, [field]: "" }));
    return parsed;
  }

  async function reload() {
    setLoading(true);
    setError("");
    try {
      const [orderRows, handovers] = await Promise.all([
        api<Order[]>("/cleaning/orders"),
        api<Record<string, Order[]>>("/cleaning/handover"),
      ]);
      setOrders(orderRows);
      setHandoverGroups(handovers);
      if (selectedId && !orderRows.some((order) => order.id === selectedId)) {
        setSelectedId(""); setSelectedOrder(null); setItems([]); setProgress(null);
      }
    } catch (err) {
      setError(displayError(err, "Không tải được phiếu vệ sinh."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void reload(); }, []);

  async function loadOrder(orderId: string) {
    const requestId = ++orderRequestId.current;
    if (!orderId) { setSelectedId(""); setDetailLoading(false); setSelectedOrder(null); setItems([]); setProgress(null); return; }
    setSelectedId(orderId);
    setDetailLoading(true);
    setError("");
    try {
      const [order, progressRead, itemRows] = await Promise.all([
        api<Order>(`/cleaning/orders/${orderId}`),
        api<Progress>(`/cleaning/orders/${orderId}/progress`),
        api<Item[]>(`/cleaning/orders/${orderId}/items`),
      ]);
      if (requestId !== orderRequestId.current) return;
      setSelectedOrder(order); setProgress(progressRead); setItems(itemRows);
      setProgressValues(Object.fromEntries(itemRows.map((item) => [item.id, String(item.progress)])));
    } catch (err) {
      if (requestId !== orderRequestId.current) return;
      setError(displayError(err, "Không tải được chi tiết phiếu."));
      setSelectedOrder(null);
    } finally {
      if (requestId === orderRequestId.current) setDetailLoading(false);
    }
  }

  async function perform<T>(fallback: string, action: () => Promise<T>, success: (result: T) => string): Promise<T | null> {
    setBusy(true); setError(""); setMessage("");
    try {
      const result = await action();
      setMessage(success(result));
      return result;
    } catch (err) {
      setError(displayError(err, fallback));
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function refreshSelected() {
    await reload();
    if (selectedId) await loadOrder(selectedId);
  }

  async function loadZones() {
    let id = "";
    try { id = validUuid(zoneId, "Mã khu vực"); }
    catch (err) { setError(err instanceof Error ? err.message : "Mã khu vực không hợp lệ."); return; }
    setBusy(true); setError("");
    try { setZoneVersions(await api<ZoneVersion[]>(`/cleaning/zones/${id}/versions`)); }
    catch (err) { setError(displayError(err, "Không tải được phiên bản khu vực.")); }
    finally { setBusy(false); }
  }

  async function createZoneVersion(event: FormEvent) {
    event.preventDefault();
    try {
      const id = validUuid(zoneId, "Mã khu vực");
      const areaValue = validateNumber("area", area, "Diện tích", 0.01, null);
      if (areaValue === null) return;
      const result = await perform("Không tạo được phiên bản khu vực.", () => api<ZoneVersion>(`/cleaning/zones/${id}/versions`, {
        method: "POST", body: JSON.stringify({
          name: zoneName.trim(), area_m2: areaValue, surface: surface.trim(),
          valid_from: new Date(zoneValidFrom).toISOString(), valid_to: zoneValidTo ? new Date(zoneValidTo).toISOString() : null,
          hours: [],
        }),
      }), (row) => `Đã tạo phiên bản ${row.id}.`);
      if (result) { setZoneName(""); await loadZones(); }
    } catch (err) { setError(err instanceof Error ? err.message : "Dữ liệu khu vực không hợp lệ."); }
  }

  async function createPlan(event: FormEvent) {
    event.preventDefault();
    try {
      const id = validUuid(zoneId, "Mã khu vực");
      const days = frequency === "weekly" ? planDays.split(/[\s,;]+/).filter(Boolean).map(Number) : [];
      if (days.some((day) => !Number.isInteger(day) || day < 0 || day > 6)) throw new Error("Ngày trong tuần phải là số từ 0 đến 6.");
      if (firstDay > lastDay) throw new Error("Ngày kết thúc phải từ ngày bắt đầu trở đi.");
      const durationValue = validateNumber("duration", planDuration, "Thời lượng", 1, 1440, true);
      if (durationValue === null) return;
      const created = await perform("Không tạo được kế hoạch.", () => api<Plan>("/cleaning/plans", {
        method: "POST", body: JSON.stringify({
          zone_id: id, freq: frequency, times: parseTimes(planTimes), duration_minutes: durationValue,
          weekdays: days, first_day: firstDay, last_day: lastDay, exclusions: [],
        }),
      }), (row) => `Đã tạo kế hoạch ${row.id} (${row.state}).`);
      if (created) { setPlan(created); setPublishResult(null); }
    } catch (err) { setError(err instanceof Error ? err.message : "Dữ liệu kế hoạch không hợp lệ."); }
  }

  async function createOrder(event: FormEvent) {
    event.preventDefault();
    try {
      const id = validUuid(zoneId, "Mã khu vực");
      if (new Date(orderDue) <= new Date(orderStart)) throw new Error("Hạn hoàn thành phải sau thời điểm bắt đầu.");
      const evidenceCount = validateNumber("evidenceCount", requiredEvidence, "Số bằng chứng cần nộp", 0, 50, true);
      if (evidenceCount === null) return;
      const created = await perform("Không tạo được phiếu.", () => api<Order>("/cleaning/orders", {
        method: "POST", body: JSON.stringify({ zone_id: id, source: "adhoc", start_at: new Date(orderStart).toISOString(),
          due_at: new Date(orderDue).toISOString(), required_evidence: evidenceCount }),
      }), (row) => `Đã tạo phiếu ${row.id}.`);
      if (created) { await reload(); await loadOrder(created.id); }
    } catch (err) { setError(err instanceof Error ? err.message : "Dữ liệu phiếu không hợp lệ."); }
  }

  async function submitComplaint(event: FormEvent) {
    event.preventDefault();
    try {
      const id = validUuid(complaintZone, "Mã khu vực");
      const created = await perform("Không gửi được phản ánh.", () => api<Order>("/cleaning/complaints", {
        method: "POST", body: JSON.stringify({ zone_id: id }),
      }), (row) => `Đã gửi phản ánh, phiếu ${row.id} đang chờ xác minh.`);
      if (created) { setComplaintZone(""); await reload(); await loadOrder(created.id); }
    } catch (err) { setError(err instanceof Error ? err.message : "Mã khu vực không hợp lệ."); }
  }

  async function applyPlanAction(kind: "approve" | "publish") {
    if (!plan) return;
    if (kind === "approve") {
      const result = await perform("Không duyệt được kế hoạch.", () => api<Plan>(`/cleaning/plans/${plan.id}/approve`, { method: "POST" }),
        (row) => `Kế hoạch ${row.id}: ${row.state}.`);
      if (result) setPlan(result);
    } else {
      const result = await perform("Không công bố được kế hoạch.", () => api<{ created: number; skipped: number; conflicts: string[] }>(
        `/cleaning/plans/${plan.id}/publish`, { method: "POST" }),
      (row) => `Đã công bố: ${row.created} phiếu, bỏ qua ${row.skipped}, ${row.conflicts.length} xung đột.`);
      if (result) setPublishResult(result);
    }
  }

  async function assignOrder(event: FormEvent) {
    event.preventDefault();
    if (!selectedOrder) return;
    let assignees: string[];
    try { assignees = parseUuidList(assigneeIds, "mã người thực hiện"); }
    catch (err) { setError(err instanceof Error ? err.message : "Mã người thực hiện không hợp lệ."); return; }
    const result = await perform("Không phân công được phiếu.", () => api<Order>(`/cleaning/orders/${selectedOrder.id}/assign`, {
      method: "POST", body: JSON.stringify({ assignees }),
    }), (row) => `Đã cập nhật phân công cho phiếu ${row.id}.`);
    if (result) await refreshSelected();
  }

  async function addItem(event: FormEvent) {
    event.preventDefault();
    if (!selectedOrder) return;
    const created = await perform("Không thêm được hạng mục.", () => api<Item>(`/cleaning/orders/${selectedOrder.id}/items`, {
      method: "POST", body: JSON.stringify({ mandatory: newItemMandatory }),
    }), (row) => `Đã thêm hạng mục ${row.id}.`);
    if (created) await refreshSelected();
  }

  async function updateProgress(item: Item) {
    try {
      const value = Number(progressValues[item.id]);
      if (!Number.isFinite(value) || value < 0 || value > 1) throw new Error("Tiến độ nhập từ 0 đến 1.");
      const result = await perform("Không cập nhật được tiến độ.", () => api<Item>(
        `/cleaning/orders/${item.order_id}/items/${item.id}/progress`, {
          method: "POST", body: JSON.stringify({ expected_ver: item.ver, progress: value }),
        }), (row) => `Đã lưu tiến độ hạng mục (${Math.round(row.progress * 100)}%).`);
      if (result) await refreshSelected();
    } catch (err) { setError(err instanceof Error ? err.message : "Tiến độ không hợp lệ."); }
  }

  async function proposeHandover(event: FormEvent) {
    event.preventDefault();
    if (!selectedOrder) return;
    try {
      const id = receiverId.trim() ? validUuid(receiverId, "Mã người nhận") : null;
      const result = await perform(
        "Không đề xuất được bàn giao.",
        () => api<HandoverResult>(`/cleaning/orders/${selectedOrder.id}/handover`, {
          method: "POST", body: JSON.stringify({ receiver_id: id }),
        }),
        (row) => row.pending ? "Đã gửi đề xuất, chờ người nhận xác nhận." : "Đã ghi nhận bàn giao; quản lý cần theo dõi.",
      );
      if (result) await refreshSelected();
    } catch (err) { setError(err instanceof Error ? err.message : "Mã người nhận không hợp lệ."); }
  }

  async function acceptHandover() {
    if (!selectedOrder) return;
    const result = await perform("Không xác nhận được bàn giao.", () => api<Order>(
      `/cleaning/orders/${selectedOrder.id}/handover/accept`, { method: "POST" }), (row) => `Đã nhận bàn giao phiếu ${row.id}.`);
    if (result) await refreshSelected();
  }

  const filteredOrders = useMemo(() => stateFilter === "all" ? orders : orders.filter((order) => order.state === stateFilter), [orders, stateFilter]);
  const pageCount = Math.max(1, Math.ceil(filteredOrders.length / 10));
  const visibleOrders = filteredOrders.slice(page * 10, page * 10 + 10);

  return (
    <main className="business-page cleaning-page" aria-labelledby="cleaning-title">
      <header className="business-header">
        <div><p className="business-eyebrow">01 · V-CLEAN</p><h1 id="cleaning-title">Dịch vụ vệ sinh</h1>
          <p>Phiếu công việc, lịch vệ sinh, khu vực và bàn giao ca.</p></div>
        <button type="button" disabled={loading || busy} onClick={() => void reload()}>Tải lại</button>
      </header>
      {error && <p className="business-alert" role="alert">{error}</p>}
      {message && <p className="business-message" role="status">{message}</p>}

      <section aria-labelledby="orders-title">
        <h2 id="orders-title">Phiếu công việc</h2>
        <label>Trạng thái
          <select value={stateFilter} onChange={(event) => { setStateFilter(event.target.value); setPage(0); }}>
            <option value="all">Tất cả</option>{orderStates.map((state) => <option key={state} value={state}>{stateLabel(state)}</option>)}
          </select>
        </label>
        {loading ? <p role="status">Đang tải phiếu…</p> : filteredOrders.length === 0 ? <p>Không có phiếu phù hợp.</p> : <>
          <table><thead><tr><th>Phiếu</th><th>Khu vực</th><th>Trạng thái</th><th>Thời hạn</th><th>Người thực hiện</th></tr></thead>
            <tbody>{visibleOrders.map((order) => <tr key={order.id}>
              <td><button type="button" className="business-link" onClick={() => void loadOrder(order.id)}>{order.id}</button></td>
              <td>{order.zone_id}</td><td>{stateLabel(order.state)}</td><td>{new Date(order.due_at).toLocaleString()}</td>
              <td>{order.assignees.length ? order.assignees.join(", ") : "Chưa phân công"}</td>
            </tr>)}</tbody></table>
          <div className="business-pager"><span>Trang {page + 1}/{pageCount} · {filteredOrders.length} phiếu</span>
            <button type="button" disabled={page === 0} onClick={() => setPage((value) => Math.max(0, value - 1))}>Trước</button>
            <button type="button" disabled={page + 1 >= pageCount} onClick={() => setPage((value) => Math.min(pageCount - 1, value + 1))}>Sau</button>
          </div>
        </>}
        <form className="business-form" onSubmit={createOrder}>
          <h3>Tạo phiếu công việc</h3>
          <label>Mã khu vực<input value={zoneId} onChange={(event) => setZoneId(event.target.value)} required /></label>
          <label>Bắt đầu<input type="datetime-local" value={orderStart} onChange={(event) => setOrderStart(event.target.value)} required /></label>
          <label>Hạn hoàn thành<input type="datetime-local" value={orderDue} onChange={(event) => setOrderDue(event.target.value)} required /></label>
          <label>Số bằng chứng cần nộp<input type="number" value={requiredEvidence}
            aria-invalid={Boolean(numericErrors.evidenceCount)} aria-describedby={numericErrors.evidenceCount ? "evidence-count-error" : undefined}
            onChange={(event) => { setRequiredEvidence(event.target.value); setNumericErrors((current) => ({ ...current, evidenceCount: "" })); }} /></label>
          {numericErrors.evidenceCount && <p id="evidence-count-error" role="alert">{numericErrors.evidenceCount}</p>}
          <button disabled={busy}>Tạo phiếu</button>
        </form>
      </section>

      <section aria-labelledby="plan-title">
        <h2 id="plan-title">Kế hoạch vệ sinh</h2>
        <form className="business-form" onSubmit={createPlan}>
          <label>Mã khu vực<input value={zoneId} onChange={(event) => setZoneId(event.target.value)} required /></label>
          <label>Tần suất<select value={frequency} onChange={(event) => setFrequency(event.target.value as "daily" | "weekly")}>
            <option value="daily">Hằng ngày</option><option value="weekly">Hằng tuần</option></select></label>
          <label>Giờ thực hiện<input value={planTimes} onChange={(event) => setPlanTimes(event.target.value)} placeholder="06:00, 18:00" required /></label>
          <label>Thời lượng (phút)<input type="number" value={planDuration}
            aria-invalid={Boolean(numericErrors.duration)} aria-describedby={numericErrors.duration ? "plan-duration-error" : undefined}
            onChange={(event) => { setPlanDuration(event.target.value); setNumericErrors((current) => ({ ...current, duration: "" })); }} /></label>
          {numericErrors.duration && <p id="plan-duration-error" role="alert">{numericErrors.duration}</p>}
          {frequency === "weekly" && <label>Ngày trong tuần (0–6)<input value={planDays} onChange={(event) => setPlanDays(event.target.value)} required /></label>}
          <label>Từ ngày<input type="date" value={firstDay} onChange={(event) => setFirstDay(event.target.value)} required /></label>
          <label>Đến ngày<input type="date" value={lastDay} onChange={(event) => setLastDay(event.target.value)} required /></label>
          <button disabled={busy}>Tạo kế hoạch</button>
        </form>
        {plan && <article className="business-card"><h3>Kế hoạch {plan.id}</h3><p>Trạng thái: {stateLabel(plan.state)} · {plan.first_day} – {plan.last_day}</p>
          <p>Người lập: {plan.owner_id} · Người duyệt: {plan.approver_id ?? "Chưa duyệt"}</p>
          {can("01.approve_schedule", { kind: "zone", id: plan.zone_id }) && Boolean(userId) && plan.owner_id !== userId && <button type="button" disabled={busy || plan.state !== "draft"} onClick={() => void applyPlanAction("approve")}>Duyệt kế hoạch</button>}
          {can("01.approve_schedule", { kind: "zone", id: plan.zone_id }) && Boolean(userId) && plan.owner_id !== userId && <button type="button" disabled={busy || plan.state !== "approved"} onClick={() => void applyPlanAction("publish")}>Công bố kế hoạch</button>}
          {publishResult && <p>Đã tạo {publishResult.created}, bỏ qua {publishResult.skipped}; xung đột: {publishResult.conflicts.join("; ") || "không có"}</p>}
        </article>}
      </section>

      <section aria-labelledby="complaint-title">
        <h2 id="complaint-title">Phản ánh của khách hàng</h2>
        <form className="business-form" onSubmit={submitComplaint}>
          <label>Mã khu vực cần phản ánh<input value={complaintZone} onChange={(event) => setComplaintZone(event.target.value)} required /></label>
          <button disabled={busy}>Gửi phản ánh</button>
        </form>
      </section>

      <section aria-labelledby="zone-title">
        <h2 id="zone-title">Khu vực và phiên bản</h2>
        <form className="business-form" onSubmit={(event) => { event.preventDefault(); void loadZones(); }}>
          <label>Mã khu vực<input value={zoneId} onChange={(event) => setZoneId(event.target.value)} required /></label>
          <button type="submit" disabled={busy}>Tải phiên bản</button>
        </form>
        {zoneVersions.length === 0 ? <p>Chưa có phiên bản khu vực được tải.</p> : <ul>{zoneVersions.map((version) =>
          <li key={version.id}>{version.name} · {version.area_m2} m² · {version.surface} · hiệu lực từ {new Date(version.valid_from).toLocaleString()}{version.valid_to ? ` đến ${new Date(version.valid_to).toLocaleString()}` : ""}</li>,
        )}</ul>}
        <form className="business-form" onSubmit={(event) => void createZoneVersion(event)}>
          <h3>Tạo phiên bản khu vực</h3>
          <label>Tên phiên bản<input value={zoneName} onChange={(event) => setZoneName(event.target.value)} minLength={1} maxLength={120} required /></label>
          <label>Diện tích (m²)<input type="number" value={area}
            aria-invalid={Boolean(numericErrors.area)} aria-describedby={numericErrors.area ? "zone-area-error" : undefined}
            onChange={(event) => { setArea(event.target.value); setNumericErrors((current) => ({ ...current, area: "" })); }} /></label>
          {numericErrors.area && <p id="zone-area-error" role="alert">{numericErrors.area}</p>}
          <label>Bề mặt<input value={surface} onChange={(event) => setSurface(event.target.value)} maxLength={40} required /></label>
          <label>Bắt đầu hiệu lực<input type="datetime-local" value={zoneValidFrom} onChange={(event) => setZoneValidFrom(event.target.value)} required /></label>
          <label>Kết thúc hiệu lực (không bắt buộc)<input type="datetime-local" value={zoneValidTo} onChange={(event) => setZoneValidTo(event.target.value)} /></label>
          <button disabled={busy}>Tạo phiên bản</button>
        </form>
      </section>

      <section aria-labelledby="detail-title">
        <h2 id="detail-title">Chi tiết phiếu</h2>
        <label>Chọn phiếu
          <select aria-label="Chọn phiếu" value={selectedId} onChange={(event) => void loadOrder(event.target.value)}>
            <option value="">Chọn phiếu</option>{orders.map((order) => <option key={order.id} value={order.id}>{order.id} · {order.state}</option>)}
          </select>
        </label>
        {detailLoading ? <p role="status">Đang tải chi tiết…</p> : selectedOrder && <article className="business-card">
          <h3>Phiếu {selectedOrder.id}</h3><p>Khu vực: {selectedOrder.zone_id} · Trạng thái: {stateLabel(selectedOrder.state)}</p>
          <p>Tiến độ tổng: {progress ? `${Math.round(progress.progress * 100)}%` : "Chưa có dữ liệu"}</p>
          <p>Người thực hiện: {selectedOrder.assignees.join(", ") || "Chưa phân công"}</p>
          <h4>Hạng mục</h4>
          {items.length === 0 ? <p>Phiếu chưa có hạng mục.</p> : <ul>{items.map((item) => <li key={item.id}>
            {item.id} · {Math.round(item.progress * 100)}% · phiên bản {item.ver} · {item.mandatory ? "Bắt buộc" : "Không bắt buộc"}
            {item.rework_open && " · cần làm lại"} · bằng chứng {item.evidence_count}
            <label>Tiến độ (0–1)<input type="number" min="0" max="1" step="0.01" value={progressValues[item.id] ?? String(item.progress)}
              onChange={(event) => setProgressValues((current) => ({ ...current, [item.id]: event.target.value }))} /></label>
            <button type="button" disabled={busy} onClick={() => void updateProgress(item)}>Lưu tiến độ</button>
          </li>)}</ul>}
          {selectedOrder.source === "complaint" && selectedOrder.state === "pending_verification" && <div className="business-actions">
            <button type="button" disabled={busy} onClick={() => void perform("Không xác minh được phản ánh.", () => api<Order>(`/cleaning/orders/${selectedOrder.id}/verify`, {
              method: "POST", body: JSON.stringify({ valid: true }),
            }), () => "Đã xác minh phản ánh hợp lệ.").then((row) => row && refreshSelected())}>Xác minh hợp lệ</button>
            <button type="button" disabled={busy} onClick={() => void perform("Không xác minh được phản ánh.", () => api<Order>(`/cleaning/orders/${selectedOrder.id}/verify`, {
              method: "POST", body: JSON.stringify({ valid: false }),
            }), () => "Đã đánh dấu phản ánh không hợp lệ.").then((row) => row && refreshSelected())}>Xác minh không hợp lệ</button>
          </div>}
          <form className="business-form" onSubmit={assignOrder}>
            <h4>Phân công</h4><label>Mã người thực hiện (phân cách bằng dấu phẩy)<input value={assigneeIds} onChange={(event) => setAssigneeIds(event.target.value)} required /></label>
            <button disabled={busy}>Lưu phân công</button>
          </form>
          <form className="business-form" onSubmit={addItem}>
            <h4>Thêm hạng mục</h4><label><input type="checkbox" checked={newItemMandatory} onChange={(event) => setNewItemMandatory(event.target.checked)} />Bắt buộc</label>
            <button disabled={busy}>Thêm hạng mục</button>
          </form>
          <div className="business-actions">
            <button type="button" disabled={busy} onClick={() => void perform("Không gửi được yêu cầu kiểm tra.", () => api<Order>(
              `/cleaning/orders/${selectedOrder.id}/request-inspection`, { method: "POST" }), () => "Đã gửi phiếu chờ kiểm tra.").then((row) => row && refreshSelected())}>Yêu cầu kiểm tra</button>
            <label><input type="checkbox" checked={inspectionAccepted} onChange={(event) => setInspectionAccepted(event.target.checked)} />Chấp nhận kiểm tra</label>
            {!inspectionAccepted && <label>Mã hạng mục cần làm lại<input value={reworkItemIds} onChange={(event) => setReworkItemIds(event.target.value)} /></label>}
            <button type="button" disabled={busy} onClick={() => void (async () => {
              try {
                const ids = reworkItemIds.trim() ? parseUuidList(reworkItemIds, "mã hạng mục") : [];
                const row = await perform("Không ghi nhận được kết quả kiểm tra.", () => api<Order>(`/cleaning/orders/${selectedOrder.id}/inspect`, {
                  method: "POST", body: JSON.stringify({ accepted: inspectionAccepted, rework_item_ids: ids }),
                }), () => "Đã ghi nhận kết quả kiểm tra.");
                if (row) await refreshSelected();
              } catch (err) { setError(err instanceof Error ? err.message : "Mã hạng mục không hợp lệ."); }
            })()}>Ghi kết quả kiểm tra</button>
          </div>
          <form className="business-form" onSubmit={proposeHandover}>
            <h4>Bàn giao ca</h4><label>Mã người nhận (để trống nếu báo quản lý)<input value={receiverId} onChange={(event) => setReceiverId(event.target.value)} /></label>
            <button disabled={busy}>Đề xuất bàn giao</button>
          </form>
          {selectedOrder.pending_receiver && selectedOrder.pending_receiver === userId && <button type="button" disabled={busy} onClick={() => void acceptHandover()}>Xác nhận nhận bàn giao</button>}
        </article>}
      </section>

      <section aria-labelledby="handovers-title"><h2 id="handovers-title">Theo dõi bàn giao</h2>
        {Object.keys(handoverGroups).length === 0 ? <p>Không có bàn giao đang chờ.</p> : Object.entries(handoverGroups).map(([group, rows]) =>
          <div key={group}><h3>{group}</h3><ul>{rows.map((order) => <li key={order.id}>{order.id} · {order.state} · người nhận: {order.pending_receiver ?? "chờ quản lý xử lý"}</li>)}</ul></div>,
        )}
      </section>
    </main>
  );
}
