import { useEffect, useRef, useState, type FormEvent } from "react";

import { api, apiErrorMessage } from "../api";
import { useAuth } from "../auth";

type Customer = { id: string; org_id: string; code: string; name: string };
type Contract = { id: string; customer_id: string; code: string; start: string; end: string; state: string; site_ids: string[] };
type Term = { id: string; contract_id: string; file_id: string; valid_from: string; valid_to: string | null; revision: number; state: "draft" | "approved"; maker_id: string | null; approved_by_id: string | null };
type Cadence = { freq: "daily" | "weekly"; times: string[]; duration_minutes: number; weekdays: number[] };
type Obligation = { id: string; site_id: string; term_id: string; zone_version_id: string; service_id: string; code: string; unit: string; qty: number; cadence: Cadence; criteria: Record<string, unknown>; maker_id: string | null; state: "draft" | "approved"; approved_by_id: string | null };
type Occurrence = { id: string; site_id: string; obligation_id: string; slot_at: string; due_at: string; qty: number; state: string };
type SchedulePreview = { created: number; existing: number; needs_change: number; conflicts: string[]; occurrences: Occurrence[]; obsolete_occurrence_ids: string[] };
type SettlementLine = { id: string; settlement_id: string; occurrence_id: string; due_qty: number; accepted_qty: number; unit: string; basis: Record<string, unknown>; reason: string | null };
type Confirmation = { id: string; settlement_id: string; side: string; actor_id: string | null; revision: number; decision: string; at: string; reason: string | null };
type Settlement = { id: string; site_id: string; contract_id: string; period_start: string; period_end: string; revision: number; state: string; maker_id: string | null; submitted_by_id: string | null; previous_id: string | null; reopened_by_id: string | null; reopen_reason: string | null; last_edited_by_id: string | null; lines: SettlementLine[]; confirmations: Confirmation[] };

const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const weekdays = ["Thứ hai", "Thứ ba", "Thứ tư", "Thứ năm", "Thứ sáu", "Thứ bảy", "Chủ nhật"];

function dayOffset(offset = 0): string {
  const date = new Date(Date.now() + offset * 86_400_000);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
}

function validUuid(value: string, label: string): string {
  const trimmed = value.trim();
  if (!uuidPattern.test(trimmed)) throw new Error(`${label} phải là UUID hợp lệ.`);
  return trimmed;
}

function parseTimes(value: string): string[] {
  const times = value.split(/[\s,;]+/).filter(Boolean);
  if (!times.length || times.some((time) => !/^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$/.test(time))) {
    throw new Error("Giờ thực hiện dùng định dạng HH:MM và phân cách bằng dấu phẩy.");
  }
  return times.map((time) => time.length === 5 ? `${time}:00` : time);
}

function messageFor(error: unknown, fallback: string): string {
  return apiErrorMessage(error, fallback);
}

function dateTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "Không giới hạn";
}

export default function Contracts() {
  const { session, userId, can: authCan } = useAuth();
  const can = (permission: string, contractId = selectedContractId) => authCan(permission,
    contractId ? { kind: "contract", id: contractId } : undefined);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [obligations, setObligations] = useState<Obligation[]>([]);
  const [settlements, setSettlements] = useState<Settlement[]>([]);
  const [contractObligations, setContractObligations] = useState<Obligation[]>([]);
  const [contractSettlements, setContractSettlements] = useState<Settlement[]>([]);
  const [terms, setTerms] = useState<Term[]>([]);
  const [selectedContractId, setSelectedContractId] = useState("");
  const [selectedSettlementId, setSelectedSettlementId] = useState("");
  const [settlement, setSettlement] = useState<Settlement | null>(null);
  const [schedule, setSchedule] = useState<SchedulePreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const contractDetailsRequestId = useRef(0);
  const settlementRequestId = useRef(0);

  const [customerCode, setCustomerCode] = useState("");
  const [customerName, setCustomerName] = useState("");
  const [selectedCustomerId, setSelectedCustomerId] = useState("");
  const [contractCode, setContractCode] = useState("");
  const [contractStart, setContractStart] = useState(dayOffset());
  const [contractEnd, setContractEnd] = useState(dayOffset(30));
  const [termFileId, setTermFileId] = useState("");
  const [termValidFrom, setTermValidFrom] = useState(new Date().toISOString().slice(0, 16));
  const [termValidTo, setTermValidTo] = useState("");

  const [obligationTermId, setObligationTermId] = useState("");
  const [zoneVersionId, setZoneVersionId] = useState("");
  const [serviceId, setServiceId] = useState("");
  const [obligationCode, setObligationCode] = useState("");
  const [unit, setUnit] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [quantityError, setQuantityError] = useState("");
  const [frequency, setFrequency] = useState<"daily" | "weekly">("daily");
  const [cadenceTimes, setCadenceTimes] = useState("06:00");
  const [duration, setDuration] = useState("60");
  const [cadenceDays, setCadenceDays] = useState("0,1,2,3,4,5,6");
  const [criteriaText, setCriteriaText] = useState("{}");
  const [calendarStart, setCalendarStart] = useState(dayOffset());
  const [calendarEnd, setCalendarEnd] = useState(dayOffset(7));
  const [periodStart, setPeriodStart] = useState(dayOffset(-7));
  const [periodEnd, setPeriodEnd] = useState(dayOffset(-1));
  const [lineValues, setLineValues] = useState<Record<string, { accepted: string; reason: string }>>({});
  const [confirmationSide, setConfirmationSide] = useState<"customer" | "provider">("customer");
  const [confirmationDecision, setConfirmationDecision] = useState<"confirm" | "return">("confirm");
  const [confirmationReason, setConfirmationReason] = useState("");
  const [reopenReason, setReopenReason] = useState("");

  async function loadAll() {
    setLoading(true); setError("");
    const results = await Promise.allSettled([
      api<Customer[]>("/contracts/customers"), api<Contract[]>("/contracts/contracts"),
      api<Obligation[]>("/contracts/obligations"), api<Settlement[]>("/contracts/settlements"),
    ]);
    const [customerResult, contractResult, obligationResult, settlementResult] = results;
    if (customerResult.status === "fulfilled") setCustomers(customerResult.value);
    if (contractResult.status === "fulfilled") setContracts(contractResult.value);
    if (obligationResult.status === "fulfilled") setObligations(obligationResult.value);
    if (settlementResult.status === "fulfilled") setSettlements(settlementResult.value);
    const failed = results.find((result) => result.status === "rejected");
    if (failed?.status === "rejected") setError(messageFor(failed.reason, "Không tải được dữ liệu hợp đồng."));
    setLoading(false);
  }

  useEffect(() => { void loadAll(); }, []);

  async function loadContractDetails(contractId: string) {
    const requestId = ++contractDetailsRequestId.current;
    settlementRequestId.current += 1;
    setSelectedSettlementId("");
    setSettlement(null);
    setSelectedContractId(contractId);
    setSchedule(null);
    setTerms([]); setContractObligations([]); setContractSettlements([]);
    if (!contractId) return;
    setError("");
    const [termResult, obligationResult, settlementResult] = await Promise.allSettled([
      api<Term[]>(`/contracts/contracts/${contractId}/terms`),
      api<Obligation[]>(`/contracts/obligations?contract_id=${encodeURIComponent(contractId)}`),
      api<Settlement[]>(`/contracts/settlements?contract_id=${encodeURIComponent(contractId)}`),
    ]);
    if (requestId !== contractDetailsRequestId.current) return;
    if (termResult.status === "fulfilled") setTerms(termResult.value);
    if (obligationResult.status === "fulfilled") setContractObligations(obligationResult.value);
    if (settlementResult.status === "fulfilled") setContractSettlements(settlementResult.value);
    const failed = [termResult, obligationResult, settlementResult].find((result) => result.status === "rejected");
    if (failed?.status === "rejected") setError(messageFor(failed.reason, "Không tải được chi tiết hợp đồng."));
  }

  async function perform<T>(fallback: string, action: () => Promise<T>, success: (result: T) => string): Promise<T | null> {
    setBusy(true); setError(""); setMessage("");
    try {
      const result = await action();
      setMessage(success(result));
      return result;
    } catch (err) {
      setError(messageFor(err, fallback));
      return null;
    } finally { setBusy(false); }
  }

  async function createCustomer(event: FormEvent) {
    event.preventDefault();
    const created = await perform("Không tạo được khách hàng.", () => api<Customer>("/contracts/customers", {
      method: "POST", body: JSON.stringify({ code: customerCode.trim(), name: customerName.trim() }),
    }), (row) => `Đã tạo khách hàng ${row.code} · ${row.id}.`);
    if (created) { setCustomerCode(""); setCustomerName(""); await loadAll(); }
  }

  async function createContract(event: FormEvent) {
    event.preventDefault();
    try {
      if (!selectedCustomerId) throw new Error("Chọn khách hàng trước khi tạo hợp đồng.");
      if (!session?.site_id) throw new Error("Chưa chọn cơ sở làm việc.");
      if (contractEnd < contractStart) throw new Error("Ngày kết thúc hợp đồng phải từ ngày bắt đầu trở đi.");
      const created = await perform("Không tạo được hợp đồng.", () => api<Contract>("/contracts/contracts", {
        method: "POST", body: JSON.stringify({ customer_id: selectedCustomerId, code: contractCode.trim(),
          start: contractStart, end: contractEnd, site_ids: [session.site_id] }),
      }), (row) => `Đã tạo hợp đồng ${row.code} · ${row.id}.`);
      if (created) { setContractCode(""); await loadAll(); await loadContractDetails(created.id); }
    } catch (err) { setError(err instanceof Error ? err.message : "Dữ liệu hợp đồng không hợp lệ."); }
  }

  async function createTerm(event: FormEvent) {
    event.preventDefault();
    if (!selectedContractId) { setError("Chọn hợp đồng trước khi thêm phụ lục."); return; }
    try {
      const fileId = validUuid(termFileId, "Mã tệp văn bản");
      const from = new Date(termValidFrom);
      const to = termValidTo ? new Date(termValidTo) : null;
      if (to && to <= from) throw new Error("Thời điểm kết thúc phải sau thời điểm bắt đầu.");
      const created = await perform("Không tạo được phụ lục.", () => api<Term>(`/contracts/contracts/${selectedContractId}/terms`, {
        method: "POST", body: JSON.stringify({ file_id: fileId, valid_from: from.toISOString(), valid_to: to?.toISOString() ?? null }),
      }), (row) => `Đã tạo phụ lục phiên bản ${row.revision} (${row.state}).`);
      if (created) { setTermFileId(""); await loadContractDetails(selectedContractId); }
    } catch (err) { setError(err instanceof Error ? err.message : "Thông tin phụ lục không hợp lệ."); }
  }

  async function approveTerm(term: Term) {
    const result = await perform("Không duyệt được phụ lục.", () => api<Term>(
      `/contracts/contracts/${term.contract_id}/terms/${term.id}/approve`, { method: "POST" }),
    (row) => `Phụ lục ${row.revision}: ${row.state}.`);
    if (result) await loadContractDetails(term.contract_id);
  }

  async function createObligation(event: FormEvent) {
    event.preventDefault();
    try {
      if (!selectedContractId) throw new Error("Chọn hợp đồng trước khi khai báo nghĩa vụ.");
      const termId = validUuid(obligationTermId, "Mã phụ lục");
      const zoneId = validUuid(zoneVersionId, "Mã phiên bản khu vực");
      const service = validUuid(serviceId, "Mã dịch vụ");
      const days = frequency === "weekly" ? cadenceDays.split(/[\s,;]+/).filter(Boolean).map(Number) : [];
      if (days.some((day) => !Number.isInteger(day) || day < 0 || day > 6)) throw new Error("Ngày trong tuần phải là số từ 0 đến 6.");
      const quantityValue = Number(quantity);
      if (!quantity.trim() || !Number.isFinite(quantityValue) || quantityValue < 0.0001) {
        setQuantityError("Khối lượng định mức phải là số ít nhất 0.0001.");
        return;
      }
      setQuantityError("");
      const criteria = JSON.parse(criteriaText) as Record<string, unknown>;
      if (!criteria || typeof criteria !== "object" || Array.isArray(criteria)) throw new Error("Tiêu chí phải là một đối tượng JSON.");
      const created = await perform("Không khai báo được nghĩa vụ.", () => api<Obligation>("/contracts/obligations", {
        method: "POST", body: JSON.stringify({ term_id: termId, zone_version_id: zoneId, service_id: service,
          code: obligationCode.trim(), unit: unit.trim(), qty: quantityValue,
          cadence: { freq: frequency, times: parseTimes(cadenceTimes), duration_minutes: Number(duration), weekdays: days },
          criteria }),
      }), (row) => `Đã khai báo nghĩa vụ ${row.code} (${row.state}).`);
      if (created) { setObligationCode(""); await loadContractDetails(selectedContractId); }
    } catch (err) { setError(err instanceof Error ? err.message : "Dữ liệu nghĩa vụ không hợp lệ."); }
  }

  async function approveObligation(obligation: Obligation) {
    const result = await perform("Không duyệt được nghĩa vụ.", () => api<Obligation>(
      `/contracts/obligations/${obligation.id}/approve`, { method: "POST" }),
    (row) => `Nghĩa vụ ${row.code}: ${row.state}.`);
    if (result) await loadContractDetails(selectedContractId);
  }

  function scheduleBody() {
    if (calendarEnd < calendarStart) throw new Error("Ngày kết thúc phải từ ngày bắt đầu trở đi.");
    if ((new Date(calendarEnd).getTime() - new Date(calendarStart).getTime()) / 86_400_000 > 365) throw new Error("Khoảng lịch không được vượt quá 366 ngày.");
    return { first_day: calendarStart, last_day: calendarEnd };
  }

  async function runSchedule(kind: "preview" | "publish") {
    if (!selectedContractId) { setError("Chọn hợp đồng trước khi xem lịch."); return; }
    try {
      const body = scheduleBody();
      const suffix = kind === "preview" ? "/occurrences/preview" : "/occurrences";
      const result = await perform("Không xử lý được lịch dự kiến.", () => api<SchedulePreview>(
        `/contracts/contracts/${selectedContractId}${suffix}`, { method: "POST", body: JSON.stringify(body) }),
      (row) => kind === "preview" ? `Dự kiến ${row.created} mới, ${row.existing} đã có, ${row.needs_change} cần đổi.`
        : `Đã công bố ${row.created} lịch; ${row.conflicts.length} xung đột.`);
      if (result) setSchedule(result);
    } catch (err) { setError(err instanceof Error ? err.message : "Khoảng ngày không hợp lệ."); }
  }

  async function loadSettlement(id: string) {
    const requestId = ++settlementRequestId.current;
    setSelectedSettlementId(id);
    setSettlement(null);
    if (!id) return;
    try {
      setError("");
      const row = await api<Settlement>(`/contracts/settlements/${id}`);
      if (requestId !== settlementRequestId.current) return;
      setSettlement(row);
      setLineValues(Object.fromEntries(row.lines.map((line) => [line.id, { accepted: String(line.accepted_qty), reason: line.reason ?? "" }])));
    } catch (err) {
      if (requestId === settlementRequestId.current) setError(messageFor(err, "Không tải được kỳ đối soát."));
    }
  }

  async function createSettlement(event: FormEvent) {
    event.preventDefault();
    try {
      if (!selectedContractId) throw new Error("Chọn hợp đồng trước khi tạo kỳ đối soát.");
      if (periodEnd < periodStart) throw new Error("Ngày kết thúc kỳ phải từ ngày bắt đầu trở đi.");
      const result = await perform("Không tạo được kỳ đối soát.", () => api<Settlement>("/contracts/settlements", {
        method: "POST", body: JSON.stringify({ contract_id: selectedContractId, period_start: periodStart, period_end: periodEnd }),
      }), (row) => `Đã tạo kỳ đối soát ${row.id}, revision ${row.revision}.`);
      if (result) { await loadContractDetails(selectedContractId); await loadSettlement(result.id); }
    } catch (err) { setError(err instanceof Error ? err.message : "Kỳ đối soát không hợp lệ."); }
  }

  async function saveSettlementLines(event: FormEvent) {
    event.preventDefault();
    if (!settlement) return;
    try {
      const lines = settlement.lines.map((line) => {
        const value = lineValues[line.id] ?? { accepted: String(line.accepted_qty), reason: "" };
        const accepted = Number(value.accepted);
        if (!Number.isFinite(accepted) || accepted < 0) throw new Error("Khối lượng chấp nhận phải là số không âm.");
        return { occurrence_id: line.occurrence_id, accepted_qty: accepted, reason: value.reason.trim() || null };
      });
      const result = await perform("Không lưu được khối lượng đối soát.", () => api<Settlement>(
        `/contracts/settlements/${settlement.id}/lines`, { method: "PUT", body: JSON.stringify({ lines }) }),
      (row) => `Đã lưu dòng đối soát revision ${row.revision}.`);
      if (result) await loadSettlement(result.id);
    } catch (err) { setError(err instanceof Error ? err.message : "Dòng đối soát không hợp lệ."); }
  }

  async function settlementAction(kind: "submit" | "confirm" | "reopen") {
    if (!settlement) return;
    try {
      let path = `/contracts/settlements/${settlement.id}/submit`;
      let init: RequestInit = { method: "POST" };
      let fallback = "Không nộp được kỳ đối soát.";
      if (kind === "confirm") {
        if (confirmationDecision === "return" && !confirmationReason.trim()) throw new Error("Khi trả lại, cần ghi lý do.");
        path = `/contracts/settlements/${settlement.id}/confirmations`;
        init = { method: "POST", body: JSON.stringify({ side: effectiveConfirmationSide, decision: confirmationDecision,
          reason: confirmationReason.trim() || null }) };
        fallback = "Không xác nhận được kỳ đối soát.";
      } else if (kind === "reopen") {
        if (!reopenReason.trim()) throw new Error("Nhập lý do mở lại kỳ đối soát.");
        path = `/contracts/settlements/${settlement.id}/reopen`;
        init = { method: "POST", body: JSON.stringify({ reason: reopenReason.trim() }) };
        fallback = "Không mở lại được kỳ đối soát.";
      }
      const result = await perform(fallback, () => api<Settlement>(path, init), (row) => `Kỳ đối soát ${row.id}: ${row.state}, revision ${row.revision}.`);
      if (result) { setReopenReason(""); await loadContractDetails(result.contract_id); await loadSettlement(result.id); }
    } catch (err) { setError(err instanceof Error ? err.message : "Thông tin thao tác không hợp lệ."); }
  }

  const visibleObligations = selectedContractId ? contractObligations : obligations;
  const visibleSettlements = selectedContractId ? contractSettlements : settlements;
  const confirmContractId = settlement?.contract_id ?? selectedContractId;
  const canConfirmCustomer = can("05.respond_sign", confirmContractId);
  const canConfirmProvider = can("05.confirm_provider", confirmContractId);
  const availableConfirmationSides = [
    ...(canConfirmCustomer ? ["customer" as const] : []),
    ...(canConfirmProvider ? ["provider" as const] : []),
  ];
  const effectiveConfirmationSide = availableConfirmationSides.includes(confirmationSide)
    ? confirmationSide : availableConfirmationSides[0] ?? confirmationSide;

  return (
    <main className="business-page contracts-page" aria-labelledby="contracts-title">
      <header className="business-header"><div><p className="business-eyebrow">05 · V-CLEAN</p><h1 id="contracts-title">Hợp đồng dịch vụ</h1>
        <p>Khách hàng, phụ lục hiệu lực, nghĩa vụ, lịch dự kiến và đối soát.</p></div>
        <button type="button" disabled={loading || busy} onClick={() => void loadAll()}>Tải lại</button></header>
      <p className="business-note">Máy chủ kiểm tra quyền và người duyệt cho từng thao tác. Dữ liệu hiển thị lấy nguyên trạng từ API theo cơ sở hiện tại.</p>
      {error && <p className="business-alert" role="alert">{error}</p>}
      {message && <p className="business-message" role="status">{message}</p>}

      <section aria-labelledby="customers-title"><h2 id="customers-title">Khách hàng</h2>
        {loading ? <p role="status">Đang tải khách hàng…</p> : customers.length === 0 ? <p>Không có khách hàng được trả về.</p> : <ul>{customers.map((customer) =>
          <li key={customer.id}>{customer.code} · {customer.name} · {customer.id}</li>)}</ul>}
        {can("05.manage_contract") && <form className="business-form" onSubmit={createCustomer}><h3>Tạo khách hàng</h3>
          <label>Mã khách hàng<input value={customerCode} onChange={(event) => setCustomerCode(event.target.value)} maxLength={80} required /></label>
          <label>Tên khách hàng<input value={customerName} onChange={(event) => setCustomerName(event.target.value)} maxLength={240} required /></label>
          <button disabled={busy}>Tạo khách hàng</button>
        </form>}
      </section>

      <section aria-labelledby="contracts-list-title"><h2 id="contracts-list-title">Hợp đồng và phụ lục</h2>
        {loading ? <p role="status">Đang tải hợp đồng…</p> : contracts.length === 0 ? <p>Không có hợp đồng được trả về.</p> : <table>
          <thead><tr><th>Ký hiệu</th><th>Khách hàng</th><th>Thời hạn</th><th>Trạng thái</th></tr></thead><tbody>{contracts.map((contract) => <tr key={contract.id}>
            <td><button className="business-link" type="button" onClick={() => void loadContractDetails(contract.id)}>{contract.code}</button><br />{contract.id}</td>
            <td>{customers.find((customer) => customer.id === contract.customer_id)?.name ?? contract.customer_id}</td>
            <td>{contract.start} – {contract.end}</td><td>{contract.state}</td>
          </tr>)}</tbody></table>}
        {can("05.manage_contract") && <form className="business-form" onSubmit={createContract}><h3>Tạo hợp đồng</h3>
          <label>Khách hàng<select value={selectedCustomerId} onChange={(event) => setSelectedCustomerId(event.target.value)} required>
            <option value="">Chọn khách hàng</option>{customers.map((customer) => <option key={customer.id} value={customer.id}>{customer.code} · {customer.name}</option>)}
          </select></label>
          <label>Ký hiệu hợp đồng<input value={contractCode} onChange={(event) => setContractCode(event.target.value)} maxLength={100} required /></label>
          <label>Bắt đầu<input type="date" value={contractStart} onChange={(event) => setContractStart(event.target.value)} required /></label>
          <label>Kết thúc<input type="date" value={contractEnd} onChange={(event) => setContractEnd(event.target.value)} required /></label>
          <button disabled={busy || customers.length === 0}>Tạo hợp đồng tại cơ sở đang chọn</button>
        </form>}
        <label>Hợp đồng đang thao tác<select aria-label="Hợp đồng đang thao tác" value={selectedContractId} onChange={(event) => void loadContractDetails(event.target.value)}>
          <option value="">Chọn hợp đồng</option>{contracts.map((contract) => <option key={contract.id} value={contract.id}>{contract.code} · {contract.state}</option>)}
        </select></label>
        {selectedContractId && <><h3>Phụ lục hợp đồng</h3>
          {terms.length === 0 ? <p>Chưa có phụ lục được trả về.</p> : <table><thead><tr><th>Phiên bản</th><th>Hiệu lực</th><th>Trạng thái</th><th>Người lập / duyệt</th><th></th></tr></thead><tbody>
            {terms.map((term) => <tr key={term.id}><td>{term.revision} · {term.id}</td><td>{dateTime(term.valid_from)} – {dateTime(term.valid_to)}</td>
              <td>{term.state}</td><td>{term.maker_id ?? "—"} / {term.approved_by_id ?? "—"}</td>
              <td>{can("05.manage_contract", term.contract_id) && Boolean(userId) && term.maker_id !== userId && <button type="button" disabled={busy || term.state === "approved"} onClick={() => void approveTerm(term)}>Duyệt phụ lục</button>}</td></tr>)}
          </tbody></table>}
          {can("05.manage_contract") && <form className="business-form" onSubmit={createTerm}><h4>Tạo phụ lục</h4>
            <label>Mã tệp văn bản đã tải<input value={termFileId} onChange={(event) => setTermFileId(event.target.value)} required /></label>
            <label>Bắt đầu hiệu lực<input type="datetime-local" value={termValidFrom} onChange={(event) => setTermValidFrom(event.target.value)} required /></label>
            <label>Kết thúc hiệu lực<input type="datetime-local" value={termValidTo} onChange={(event) => setTermValidTo(event.target.value)} /></label>
            <button disabled={busy}>Tạo phụ lục</button>
          </form>}
        </>}
      </section>

      <section aria-labelledby="obligation-title"><h2 id="obligation-title">Nghĩa vụ dịch vụ</h2>
        {!selectedContractId ? <p>Chọn hợp đồng để xem nghĩa vụ.</p> : visibleObligations.length === 0 ? <p>Không có nghĩa vụ được trả về cho hợp đồng này.</p> : <table>
          <thead><tr><th>Nghĩa vụ</th><th>Kỳ hạn</th><th>Khối lượng</th><th>Trạng thái</th><th></th></tr></thead><tbody>{visibleObligations.map((obligation) => <tr key={obligation.id}>
            <td>{obligation.code} · {obligation.id}<br />Vùng phiên bản {obligation.zone_version_id}</td><td>{obligation.term_id}</td>
            <td>{obligation.qty} {obligation.unit}</td><td>{obligation.state} · người lập {obligation.maker_id ?? "—"} · người duyệt {obligation.approved_by_id ?? "—"}</td>
            <td>{can("05.approve_obligation") && Boolean(userId) && obligation.maker_id !== userId && <button type="button" disabled={busy || obligation.state === "approved"} onClick={() => void approveObligation(obligation)}>Duyệt nghĩa vụ</button>}</td>
          </tr>)}</tbody></table>}
        {can("05.manage_contract") && <form className="business-form" onSubmit={createObligation}><h3>Khai báo nghĩa vụ</h3>
          <label>Phụ lục<select value={obligationTermId} onChange={(event) => setObligationTermId(event.target.value)} required>
            <option value="">Chọn phụ lục</option>{terms.map((term) => <option key={term.id} value={term.id}>v{term.revision} · {term.state} · {term.id}</option>)}
          </select></label>
          <label>Mã phiên bản khu vực<input value={zoneVersionId} onChange={(event) => setZoneVersionId(event.target.value)} required /></label>
          <label>Mã dịch vụ<input value={serviceId} onChange={(event) => setServiceId(event.target.value)} required /></label>
          <label>Mã nghĩa vụ<input value={obligationCode} onChange={(event) => setObligationCode(event.target.value)} maxLength={100} required /></label>
          <label>Đơn vị<input value={unit} onChange={(event) => setUnit(event.target.value)} maxLength={40} required /></label>
          <label>Khối lượng định mức<input type="number" value={quantity}
            aria-invalid={Boolean(quantityError)} aria-describedby={quantityError ? "obligation-quantity-error" : undefined}
            onChange={(event) => { setQuantity(event.target.value); setQuantityError(""); }} /></label>
          {quantityError && <p id="obligation-quantity-error" role="alert">{quantityError}</p>}
          <label>Tần suất<select value={frequency} onChange={(event) => setFrequency(event.target.value as "daily" | "weekly")}><option value="daily">Hằng ngày</option><option value="weekly">Hằng tuần</option></select></label>
          <label>Giờ thực hiện<input value={cadenceTimes} onChange={(event) => setCadenceTimes(event.target.value)} required /></label>
          <label>Thời lượng (phút)<input type="number" min="1" max="1440" value={duration} onChange={(event) => setDuration(event.target.value)} required /></label>
          {frequency === "weekly" && <label>Ngày trong tuần (0–6)<input value={cadenceDays} onChange={(event) => setCadenceDays(event.target.value)} required /></label>}
          <label>Tiêu chí (JSON object)<input value={criteriaText} onChange={(event) => setCriteriaText(event.target.value)} /></label>
          <button disabled={busy || !selectedContractId || terms.length === 0}>Khai báo nghĩa vụ</button>
        </form>}
      </section>

      <section aria-labelledby="schedule-title"><h2 id="schedule-title">Lịch dự kiến và công bố</h2>
        {(can("05.manage_contract") || can("05.view_targets")) && <form className="business-form" onSubmit={(event) => { event.preventDefault(); void runSchedule("preview"); }}>
          <label>Từ ngày<input type="date" value={calendarStart} onChange={(event) => setCalendarStart(event.target.value)} required /></label>
          <label>Đến ngày<input type="date" value={calendarEnd} onChange={(event) => setCalendarEnd(event.target.value)} required /></label>
          <button disabled={busy || !selectedContractId}>Xem trước lịch</button>
          {can("05.manage_contract") && <button type="button" disabled={busy || !selectedContractId} onClick={() => void runSchedule("publish")}>Công bố sang phiếu vệ sinh</button>}
        </form>}
        {!schedule ? <p>Chưa có bản xem trước lịch.</p> : <div className="business-card">
          <p>Mới {schedule.created} · đã có {schedule.existing} · cần thay đổi {schedule.needs_change}</p>
          {schedule.conflicts.length > 0 && <p>Xung đột: {schedule.conflicts.join("; ")}</p>}
          {schedule.occurrences.length === 0 ? <p>Không có lần dự kiến trong khoảng ngày này.</p> : <table>
            <thead><tr><th>Thời điểm</th><th>Nghĩa vụ</th><th>Khối lượng</th><th>Trạng thái</th></tr></thead><tbody>
              {schedule.occurrences.map((occurrence) => <tr key={occurrence.id}><td>{dateTime(occurrence.slot_at)}</td><td>{occurrence.obligation_id}</td><td>{occurrence.qty}</td><td>{occurrence.state}</td></tr>)}
            </tbody></table>}
        </div>}
      </section>

      <section aria-labelledby="settlement-title"><h2 id="settlement-title">Đối soát khối lượng</h2>
        {!selectedContractId ? <p>Chọn hợp đồng để xem kỳ đối soát.</p> : visibleSettlements.length === 0 ? <p>Không có kỳ đối soát được trả về.</p> : <ul>{visibleSettlements.map((row) =>
          <li key={row.id}><button className="business-link" type="button" onClick={() => void loadSettlement(row.id)}>{row.id}</button>
            · kỳ {row.period_start} – {row.period_end} · revision {row.revision} · {row.state}</li>)}</ul>}
        {can("05.make_settlement") && <form className="business-form" onSubmit={createSettlement}><h3>Tạo kỳ đối soát</h3>
          <label>Từ ngày<input type="date" value={periodStart} onChange={(event) => setPeriodStart(event.target.value)} required /></label>
          <label>Đến ngày<input type="date" value={periodEnd} onChange={(event) => setPeriodEnd(event.target.value)} required /></label>
          <button disabled={busy || !selectedContractId}>Tạo kỳ đối soát</button>
        </form>}
        {settlement && <article className="business-card"><h3>Kỳ {settlement.id}</h3>
          <p>Trạng thái: {settlement.state} · revision: {settlement.revision} · kỳ {settlement.period_start} – {settlement.period_end}</p>
          <p>Người lập: {settlement.maker_id ?? "—"} · người nộp: {settlement.submitted_by_id ?? "—"} · kỳ trước: {settlement.previous_id ?? "—"}</p>
          {settlement.reopen_reason && <p>Lý do mở lại: {settlement.reopen_reason}</p>}
          {settlement.lines.length === 0 ? <p>Chưa có dòng khối lượng trong kỳ.</p> : can("05.make_settlement") && <form className="business-form" onSubmit={saveSettlementLines}>
            <h4>Khối lượng theo lần thực hiện</h4>
            {settlement.lines.map((line) => <fieldset key={line.id} className="business-line">
              <legend>Lần {line.occurrence_id}</legend><p>Định mức: {line.due_qty} {line.unit}</p>
              <label>Chấp nhận<input type="number" min="0" step="0.0001" value={lineValues[line.id]?.accepted ?? String(line.accepted_qty)}
                onChange={(event) => setLineValues((current) => ({ ...current, [line.id]: { accepted: event.target.value, reason: current[line.id]?.reason ?? "" } }))} required /></label>
              <label>Lý do điều chỉnh<input value={lineValues[line.id]?.reason ?? line.reason ?? ""}
                onChange={(event) => setLineValues((current) => ({ ...current, [line.id]: { accepted: current[line.id]?.accepted ?? String(line.accepted_qty), reason: event.target.value } }))} /></label>
            </fieldset>)}
            <button disabled={busy}>Lưu đối chiếu khối lượng</button>
          </form>}
          <div className="business-actions">
            {can("05.make_settlement") && <button type="button" disabled={busy} onClick={() => void settlementAction("submit")}>Nộp kỳ đối soát</button>}
            {availableConfirmationSides.length > 0 && <label>Bên xác nhận<select value={effectiveConfirmationSide} onChange={(event) => setConfirmationSide(event.target.value as "customer" | "provider")}>
              {canConfirmCustomer && <option value="customer">Khách hàng</option>}{canConfirmProvider && <option value="provider">Nhà cung cấp</option>}</select></label>}
            <label>Quyết định<select value={confirmationDecision} onChange={(event) => setConfirmationDecision(event.target.value as "confirm" | "return")}>
              <option value="confirm">Xác nhận</option><option value="return">Trả lại</option></select></label>
            <label>Lý do (bắt buộc khi trả lại)<input value={confirmationReason} onChange={(event) => setConfirmationReason(event.target.value)} /></label>
            {availableConfirmationSides.length > 0 && <button type="button" disabled={busy} onClick={() => void settlementAction("confirm")}>Ghi xác nhận</button>}
          </div>
          {settlement.confirmations.length === 0 ? <p>Chưa có xác nhận.</p> : <ul>{settlement.confirmations.map((confirmation) =>
            <li key={confirmation.id}>{confirmation.side} · {confirmation.decision} · revision {confirmation.revision} · {dateTime(confirmation.at)} · {confirmation.actor_id ?? "—"}{confirmation.reason ? ` · ${confirmation.reason}` : ""}</li>)}</ul>}
          {can("05.approve_obligation") && <form className="business-form" onSubmit={(event) => { event.preventDefault(); void settlementAction("reopen"); }}>
            <label>Lý do mở lại kỳ<input value={reopenReason} onChange={(event) => setReopenReason(event.target.value)} maxLength={1000} required /></label>
            <button disabled={busy}>Mở lại kỳ đối soát</button>
          </form>}
        </article>}
      </section>
    </main>
  );
}
