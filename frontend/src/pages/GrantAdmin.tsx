import { useEffect, useRef, useState, type FormEvent } from "react";

import { api, ApiError, apiErrorMessage } from "../api";
import { useAuth } from "../auth";
import { ROLE_PERMISSIONS } from "../roles";

type GrantState = "pending" | "approved" | "active" | "rejected" | "revoked";
type ScopeKind = "site" | "floor" | "zone" | "robot" | "warehouse" | "contract";
type GrantScope = { kind: ScopeKind; id: string | null };
type GrantRead = {
  id: string;
  site_id: string;
  user_id: string;
  role: string;
  state: GrantState;
  policy_ver: number;
  valid_from: string;
  valid_to: string | null;
  scopes: GrantScope[];
  explicit_permissions: string[];
  denied_permissions: string[];
  maker_id: string;
  decision: string;
  reviewer_id: string | null;
  reason: string | null;
};

const roleCodes = ["VH", "VS", "QL", "GS", "KH", "HD", "KT", "TK", "QT", "HT"] as const;
const scopeKinds: ScopeKind[] = ["site", "floor", "zone", "robot", "warehouse", "contract"];
const conditionalPermissions = [
  "02.run_robot",
  "03.view_report",
  "03.export_report",
  "06.approve_diff",
  "05.approve_obligation",
  "05.confirm_provider",
  "05.respond_sign",
] as const;
const states: GrantState[] = ["pending", "approved", "active", "rejected", "revoked"];
const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function dateTime(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "Không giới hạn";
}

function messageFor(error: unknown, fallback: string): string {
  return apiErrorMessage(error, fallback);
}

export default function GrantAdmin() {
  const { userId, can, session } = useAuth();
  const canManage = can("07.manage_grants");
  const canDecide = can("07.approve_grant");
  const canView = canManage || canDecide;
  const [grants, setGrants] = useState<GrantRead[]>([]);
  const [selected, setSelected] = useState<GrantRead | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [filterUserId, setFilterUserId] = useState("");
  const [filterState, setFilterState] = useState("");
  const [beneficiaryId, setBeneficiaryId] = useState("");
  const [role, setRole] = useState<(typeof roleCodes)[number]>("VS");
  const [scopes, setScopes] = useState<{ kind: ScopeKind; id: string }[]>([{ kind: "site", id: "" }]);
  const [explicitPermissions, setExplicitPermissions] = useState<string[]>([]);
  const [deniedText, setDeniedText] = useState("");
  const [validFrom, setValidFrom] = useState("");
  const [validTo, setValidTo] = useState("");
  const [decisionReason, setDecisionReason] = useState("");
  const detailRequestId = useRef(0);
  const detailSelectionId = useRef<string | null>(null);
  const rolePermissions = ROLE_PERMISSIONS[role];
  const availableConditionalPermissions = conditionalPermissions.filter((permission) => rolePermissions.includes(permission));
  const exclusivePairSelected = explicitPermissions.includes("05.approve_obligation")
    && explicitPermissions.includes("05.confirm_provider");

  async function loadGrants() {
    setLoading(true);
    setError("");
    try {
      const query = new URLSearchParams();
      if (filterUserId.trim()) query.set("user_id", filterUserId.trim());
      if (filterState) query.set("state", filterState);
      const queryText = query.toString();
      const suffix = queryText ? `?${queryText}` : "";
      const rows = await api<GrantRead[]>(`/admin/grants${suffix}`);
      setGrants(rows);
    } catch (err) {
      setError(messageFor(err, "Không tải được danh sách grant."));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (canView && userId && session?.site_id) void loadGrants();
  }, [canView, userId, session?.site_id]);

  async function loadDetail(id: string, preserveError = false) {
    const requestId = ++detailRequestId.current;
    if (detailSelectionId.current !== id) {
      detailSelectionId.current = id;
      setDecisionReason("");
      setSelected(null);
    }
    if (!preserveError) setError("");
    try {
      const row = await api<GrantRead>(`/admin/grants/${id}`);
      if (requestId === detailRequestId.current) setSelected(row);
    } catch (err) {
      if (requestId === detailRequestId.current) setError(messageFor(err, "Không tải được chi tiết grant."));
    }
  }

  async function createGrant(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const target = beneficiaryId.trim();
      if (!uuidPattern.test(target)) throw new Error("Mã người hưởng phải là UUID hợp lệ.");
      if (target.toLowerCase() === userId?.toLowerCase()) throw new Error("Không thể lập yêu cầu grant cho chính mình.");
      if (exclusivePairSelected) throw new Error("Không thể gửi đồng thời 05.approve_obligation và 05.confirm_provider tại cùng cơ sở.");
      const requestScopes = scopes.map((scope, index) => {
        if (scope.kind === "site") return { kind: scope.kind };
        if (!uuidPattern.test(scope.id.trim())) throw new Error(`Phạm vi ${index + 1} cần mã UUID hợp lệ.`);
        return { kind: scope.kind, id: scope.id.trim() };
      });
      const denied = deniedText.split(/[\s,;]+/).map((item) => item.trim()).filter(Boolean);
      const body = {
        user_id: target,
        role,
        scopes: requestScopes,
        explicit_permissions: explicitPermissions,
        denied_permissions: denied,
        valid_from: validFrom ? new Date(validFrom).toISOString() : null,
        valid_to: validTo ? new Date(validTo).toISOString() : null,
      };
      const created = await api<GrantRead>("/admin/grants", { method: "POST", body: JSON.stringify(body) });
      detailRequestId.current += 1;
      detailSelectionId.current = created.id;
      setDecisionReason("");
      setSelected(created);
      setMessage(`Đã gửi yêu cầu grant ${created.id}; grant chưa có hiệu lực.`);
      await loadGrants();
    } catch (err) {
      setError(messageFor(err, "Không lập được yêu cầu grant."));
    } finally {
      setBusy(false);
    }
  }

  async function runAction(action: "decision" | "apply" | "revoke", decision?: "approved" | "rejected") {
    if (!selected) return;
    const selectedId = selected.id;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      let path = `/admin/grants/${selected.id}/revoke`;
      let init: RequestInit = { method: "POST" };
      if (action === "decision") {
        path = `/admin/grants/${selected.id}/decision`;
        init = { method: "POST", body: JSON.stringify({ decision, reason: decisionReason.trim() || null }) };
      } else if (action === "apply") {
        path = `/admin/grants/${selected.id}/apply`;
        init = { method: "POST" };
      }
      const updated = await api<GrantRead>(path, init);
      setSelected(updated);
      setMessage(action === "apply" ? "Đã áp dụng grant." : action === "revoke" ? "Đã thu hồi grant." :
        decision === "approved" ? "Đã duyệt yêu cầu; grant chờ QT áp dụng." : "Đã từ chối yêu cầu grant.");
      await loadGrants();
    } catch (err) {
      setError(messageFor(err, "Không thực hiện được thao tác với grant."));
      if (err instanceof ApiError && err.status === 409) await loadDetail(selectedId, true);
    } finally {
      setBusy(false);
    }
  }

  function togglePermission(permission: string) {
    setExplicitPermissions((current) => current.includes(permission)
      ? current.filter((value) => value !== permission) : [...current, permission]);
  }

  if (!canView || !userId) {
    return <main className="business-page"><h1>Quản lý grant</h1><p>Bạn không có quyền xem quản trị grant tại cơ sở hiện tại.</p></main>;
  }

  return (
    <main className="business-page contracts-page" aria-labelledby="grant-admin-title">
      <header className="business-header"><div><p className="business-eyebrow">07 · P07</p><h1 id="grant-admin-title">Quản lý grant</h1>
        <p>Yêu cầu bởi QT → quyết định bởi PD độc lập → QT áp dụng quyền.</p></div>
        <button type="button" disabled={loading || busy} onClick={() => void loadGrants()}>Tải lại</button>
      </header>
      {error && <p className="business-alert" role="alert">{error}</p>}
      {message && <p className="business-message" role="status">{message}</p>}

      <section aria-labelledby="grant-list-title"><h2 id="grant-list-title">Danh sách grant</h2>
        <form className="business-form" onSubmit={(event) => { event.preventDefault(); void loadGrants(); }}>
          <label>Lọc theo mã người dùng<input value={filterUserId} onChange={(event) => setFilterUserId(event.target.value)} /></label>
          <label>Trạng thái<select value={filterState} onChange={(event) => setFilterState(event.target.value)}>
            <option value="">Tất cả</option>{states.map((value) => <option key={value} value={value}>{value}</option>)}
          </select></label>
          <button type="submit" disabled={loading}>Lọc</button>
        </form>
        {loading ? <p role="status">Đang tải grant…</p> : grants.length === 0 ? <p>Không có grant phù hợp.</p> : <table>
          <thead><tr><th>Grant</th><th>Người hưởng</th><th>Vai trò</th><th>Trạng thái</th><th>Quyết định</th></tr></thead>
          <tbody>{grants.map((grant) => <tr key={grant.id}>
            <td><button type="button" className="business-link" onClick={() => void loadDetail(grant.id)}>{grant.id}</button></td>
            <td>{grant.user_id}</td><td>{grant.role}</td><td>{grant.state}</td><td>{grant.decision}</td>
          </tr>)}</tbody>
        </table>}
      </section>

      {canManage && <section aria-labelledby="grant-create-title"><h2 id="grant-create-title">Lập yêu cầu grant</h2>
        <p>Yêu cầu ở trạng thái pending chưa cấp quyền. Người lập không thể là người hưởng.</p>
        <form className="business-form" onSubmit={createGrant}>
          <label>Mã người hưởng<input value={beneficiaryId} onChange={(event) => setBeneficiaryId(event.target.value)} required /></label>
          <label>Vai trò<select value={role} onChange={(event) => {
            const nextRole = event.target.value as typeof role;
            setRole(nextRole);
            setExplicitPermissions((current) => current.filter((permission) => ROLE_PERMISSIONS[nextRole].includes(permission)));
          }}>
            {roleCodes.map((code) => <option key={code} value={code}>{code}</option>)}
          </select></label>
          <fieldset><legend>Phạm vi</legend>
            {scopes.map((scope, index) => <div className="business-line" key={index}>
              <label>Loại phạm vi<select value={scope.kind} onChange={(event) => setScopes((current) => current.map((row, at) =>
                at === index ? { ...row, kind: event.target.value as ScopeKind, id: "" } : row))}>
                {scopeKinds.map((kind) => <option key={kind} value={kind}>{kind}</option>)}
              </select></label>
              {scope.kind !== "site" && <label>Mã tài nguyên<input value={scope.id} onChange={(event) => setScopes((current) => current.map((row, at) =>
                at === index ? { ...row, id: event.target.value } : row))} required /></label>}
              {scopes.length > 1 && <button type="button" onClick={() => setScopes((current) => current.filter((_, at) => at !== index))}>Bỏ phạm vi</button>}
            </div>)}
            <button type="button" onClick={() => setScopes((current) => [...current, { kind: "site", id: "" }])}>Thêm phạm vi</button>
          </fieldset>
          <fieldset><legend>Quyền conditional cấp tường minh</legend>
            <p>Quyền 07.approve_grant không thể cấp qua API và không xuất hiện trong danh sách này.</p>
            {availableConditionalPermissions.map((permission) => <label key={permission}>
              <input type="checkbox" checked={explicitPermissions.includes(permission)} onChange={() => togglePermission(permission)} />
              {permission}
            </label>)}
            {exclusivePairSelected && <p className="business-alert" role="alert">
              05.approve_obligation và 05.confirm_provider loại trừ lẫn nhau tại cùng cơ sở; bỏ chọn một quyền trước khi gửi.
            </p>}
          </fieldset>
          <label>Quyền từ chối (mã quyền, phân cách bằng dấu phẩy hoặc xuống dòng)<textarea value={deniedText}
            onChange={(event) => setDeniedText(event.target.value)} /></label>
          <label>Bắt đầu hiệu lực (không bắt buộc)<input type="datetime-local" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} /></label>
          <label>Kết thúc hiệu lực (không bắt buộc)<input type="datetime-local" value={validTo} onChange={(event) => setValidTo(event.target.value)} /></label>
          <button type="submit" disabled={busy}>Gửi yêu cầu</button>
        </form>
      </section>}

      <section aria-labelledby="grant-detail-title"><h2 id="grant-detail-title">Chi tiết grant</h2>
        {!selected ? <p>Chọn một grant trong danh sách để xem chi tiết.</p> : <article className="business-card">
          <h3>Grant {selected.id}</h3>
          <p>Trạng thái: {selected.state} · quyết định: {selected.decision} · policy v{selected.policy_ver}</p>
          <p>Người hưởng: {selected.user_id} · vai trò: {selected.role} · người lập: {selected.maker_id}</p>
          <p>Người duyệt: {selected.reviewer_id ?? "Chưa có"} · lý do: {selected.reason ?? "—"}</p>
          <p>Hiệu lực: {dateTime(selected.valid_from)} – {dateTime(selected.valid_to)}</p>
          <p>Phạm vi: {selected.scopes.map((scope) => `${scope.kind}${scope.id ? `:${scope.id}` : ""}`).join(", ")}</p>
          <p>Quyền cấp tường minh: {selected.explicit_permissions.join(", ") || "Không có"}</p>
          <p>Quyền từ chối: {selected.denied_permissions.join(", ") || "Không có"}</p>
          {canDecide && selected.state === "pending" && userId !== selected.maker_id && userId !== selected.user_id && <div className="business-actions">
            <label>Lý do quyết định<input value={decisionReason} onChange={(event) => setDecisionReason(event.target.value)} /></label>
            <button type="button" disabled={busy} onClick={() => void runAction("decision", "approved")}>Duyệt grant</button>
            <button type="button" disabled={busy || !decisionReason.trim()} onClick={() => void runAction("decision", "rejected")}>Từ chối grant</button>
          </div>}
          {canManage && selected.state === "approved" && userId !== selected.user_id && <button type="button" disabled={busy}
            onClick={() => void runAction("apply")}>Áp dụng grant</button>}
          {canManage && ["pending", "approved", "active"].includes(selected.state) && <button type="button" disabled={busy}
            onClick={() => void runAction("revoke")}>Thu hồi grant</button>}
        </article>}
      </section>
    </main>
  );
}
