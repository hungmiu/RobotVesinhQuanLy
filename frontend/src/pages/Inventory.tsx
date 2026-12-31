import { useEffect, useMemo, useState, type FormEvent } from "react";

import { api } from "../api";
import { useAuth } from "../auth";

type Balance = {
  site_id: string;
  warehouse_id: string;
  lot_id: string;
  material_id: string;
  on_hand: string;
  reserved: string;
  available: string;
  minimum: string;
  warehouse_code: string;
  warehouse_name: string;
  material_code: string;
  material_name: string;
  base_unit: string;
  lot_code: string;
  expires_on: string | null;
};
type LowStockAlert = {
  warehouse_id: string;
  warehouse_code: string;
  warehouse_name: string;
  material_id: string;
  material_code: string;
  material_name: string;
  base_unit: string;
  minimum: string;
  available: string;
  lot_count: number;
};

type Document = { id: string; state: string };
type Count = {
  id: string;
  warehouse_id: string;
  lot_id: string;
  expected: string;
  actual: string;
  difference: string;
  counted_by: string;
  state: string;
  decision_reason: string | null;
};
type Replenishment = { id: string; state: string };
const positionKey = (row: Balance) => `${row.warehouse_id}:${row.lot_id}`;

export default function Inventory() {
  const { role } = useAuth();
  const [balances, setBalances] = useState<Balance[]>([]);
  const [lowStockAlerts, setLowStockAlerts] = useState<LowStockAlert[]>([]);
  const [counts, setCounts] = useState<Count[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [kind, setKind] = useState<"receipt" | "issue">("receipt");
  const [position, setPosition] = useState("");
  const [code, setCode] = useState("");
  const [quantity, setQuantity] = useState("1");
  const [actual, setActual] = useState("");
  const [rejectionReasons, setRejectionReasons] = useState<Record<string, string>>({});
  const [replenishmentQuantity, setReplenishmentQuantity] = useState("");
  const [minimumQuantity, setMinimumQuantity] = useState("");

  const selected = useMemo(() => balances.find((row) => positionKey(row) === position), [balances, position]);

  async function reload() {
    setLoading(true);
    try {
      const [rows, alerts] = await Promise.all([
        api<Balance[]>("/inventory/balances"),
        api<LowStockAlert[]>("/inventory/alerts/low-stock"),
      ]);
      setBalances(rows);
      setLowStockAlerts(alerts);
      if (!position && rows.length) setPosition(positionKey(rows[0]));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải được số dư kho.");
    } finally {
      setLoading(false);
    }
  }

  async function reloadCounts() {
    if (role !== "TK" && role !== "QL") return;
    try {
      setCounts(await api<Count[]>("/inventory/counts"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải được danh sách kiểm kê.");
    }
  }

  useEffect(() => {
    void reload();
    void reloadCounts();
    // Load once; a posted transaction refreshes the view explicitly.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function submitDocument(event: FormEvent) {
    event.preventDefault();
    if (!selected) {
      setError("Chưa có lô hàng trong danh sách tồn để chọn.");
      return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const draft = await api<Document>("/inventory/documents", {
        method: "POST",
        body: JSON.stringify({
          warehouse_id: selected.warehouse_id,
          code,
          kind,
          lot_id: selected.lot_id,
          quantity,
          unit: selected.base_unit,
        }),
      });
      const posted = await api<Document>(`/inventory/documents/${draft.id}/post`, { method: "POST" });
      setMessage(`Chứng từ ${code} đã ghi sổ (${posted.state}).`);
      setCode("");
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không ghi được chứng từ.");
    } finally {
      setBusy(false);
    }
  }

  async function submitCount(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await api<Count>("/inventory/counts", {
        method: "POST",
        body: JSON.stringify({ warehouse_id: selected.warehouse_id, lot_id: selected.lot_id, actual }),
      });
      setMessage(`Đã lưu kiểm kê ${result.id}. Chênh lệch ${result.difference} ${selected.base_unit}; đang chờ người khác duyệt.`);
      setActual("");
      await reloadCounts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không lưu được phiếu kiểm kê.");
    } finally {
      setBusy(false);
    }
  }

  async function approveCount(countId: string) {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await api<Count>(`/inventory/counts/${countId}/decision`, {
        method: "POST",
        body: JSON.stringify({ approve: true }),
      });
      setMessage(result.state === "stale"
        ? "Phiếu kiểm kê đã cũ; hãy kiểm kê lại."
        : "Đã duyệt kiểm kê độc lập và ghi chứng từ điều chỉnh.");
      await Promise.all([reload(), reloadCounts()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không duyệt được kiểm kê.");
    } finally {
      setBusy(false);
    }
  }

  async function rejectCount(countId: string) {
    const reason = rejectionReasons[countId]?.trim();
    if (!reason) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api<Count>(`/inventory/counts/${countId}/decision`, {
        method: "POST",
        body: JSON.stringify({ approve: false, reason }),
      });
      setMessage("Đã từ chối phiếu kiểm kê.");
      setRejectionReasons((current) => ({ ...current, [countId]: "" }));
      await Promise.all([reload(), reloadCounts()]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không từ chối được kiểm kê.");
    } finally {
      setBusy(false);
    }
  }

  async function submitReplenishment(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await api<Replenishment>("/inventory/replenishments", {
        method: "POST",
        body: JSON.stringify({
          warehouse_id: selected.warehouse_id,
          material_id: selected.material_id,
          quantity: replenishmentQuantity,
        }),
      });
      setMessage(`Đã tạo đề nghị bổ sung ${result.id} (${result.state}); số dư chưa thay đổi.`);
      setReplenishmentQuantity("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tạo được đề nghị bổ sung.");
    } finally {
      setBusy(false);
    }
  }

  async function submitMinimum(event: FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await api(`/inventory/materials/${selected.material_id}/minimum`, {
        method: "PUT",
        body: JSON.stringify({ warehouse_id: selected.warehouse_id, minimum: minimumQuantity }),
      });
      setMessage(`Đã đặt mức tối thiểu ${minimumQuantity} ${selected.base_unit} cho ${selected.warehouse_code} / ${selected.material_code}.`);
      setMinimumQuantity("");
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không đặt được mức tồn tối thiểu.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main aria-labelledby="inventory-title">
      <h1 id="inventory-title">06. Vật tư</h1>
      <p>Theo dõi tồn theo kho và lô. Chứng từ nháp chỉ đổi số dư sau khi ghi sổ.</p>
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}

      <section aria-labelledby="balances-title">
        <h2 id="balances-title">Tồn kho theo điểm</h2>
        {loading ? <p>Đang tải tồn kho…</p> : balances.length === 0 ? <p>Chưa có số dư kho để hiển thị.</p> : (
          <table>
            <thead>
              <tr><th>Kho</th><th>Vật tư / lô</th><th>Tồn</th><th>Giữ chỗ</th><th>Khả dụng</th><th>Tối thiểu</th></tr>
            </thead>
            <tbody>
              {balances.map((row) => (
                <tr key={`${row.warehouse_id}:${row.lot_id}`}>
                  <td>{row.warehouse_code} · {row.warehouse_name}</td>
                  <td>{row.material_code} · {row.material_name} / {row.lot_code}</td>
                  <td>{row.on_hand} {row.base_unit}</td>
                  <td>{row.reserved} {row.base_unit}</td>
                  <td>{row.available} {row.base_unit}</td>
                  <td>{row.minimum} {row.base_unit}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section aria-labelledby="low-stock-title">
        <h2 id="low-stock-title">Cảnh báo tồn thấp theo kho và vật tư</h2>
        {lowStockAlerts.length === 0 ? <p>Không có cảnh báo tồn thấp.</p> : (
          <ul>
            {lowStockAlerts.map((alert) => (
              <li key={`${alert.warehouse_id}:${alert.material_id}`}>
                {alert.warehouse_code} · {alert.material_code} — khả dụng {alert.available} {alert.base_unit},
                ngưỡng {alert.minimum} {alert.base_unit} ({alert.lot_count} lô)
              </li>
            ))}
          </ul>
        )}
      </section>

      {role === "QT" && <section aria-labelledby="minimum-title">
        <h2 id="minimum-title">Đặt mức tồn tối thiểu</h2>
        <form onSubmit={submitMinimum}>
          <label>
            Kho và vật tư
            <select aria-label="Kho và vật tư" value={position} onChange={(event) => setPosition(event.target.value)} required>
              {balances.map((row) => (
                <option key={positionKey(row)} value={positionKey(row)}>
                  {row.warehouse_code} / {row.material_code} / {row.lot_code}
                </option>
              ))}
            </select>
          </label>
          <label>Mức tối thiểu ({selected?.base_unit ?? "đơn vị gốc"}) <input type="number" min="0" step="0.0001" required value={minimumQuantity} onChange={(event) => setMinimumQuantity(event.target.value)} /></label>
          <button disabled={busy || loading || balances.length === 0}>Lưu mức tối thiểu</button>
        </form>
      </section>}

      {role === "TK" && <section aria-labelledby="document-title">
        <h2 id="document-title">Nhập và cấp phát</h2>
        <form onSubmit={submitDocument}>
          <label>
            Kho và lô
            <select aria-label="Kho và lô" value={position} onChange={(event) => setPosition(event.target.value)} required>
              {balances.map((row) => (
                <option key={positionKey(row)} value={positionKey(row)}>
                  {row.warehouse_code} / {row.material_code} / {row.lot_code}
                </option>
              ))}
            </select>
          </label>
          <label>
            Loại phiếu
            <select aria-label="Loại phiếu" value={kind} onChange={(event) => setKind(event.target.value as "receipt" | "issue")}>
              <option value="receipt">Nhập kho</option>
              <option value="issue">Cấp phát</option>
            </select>
          </label>
          <label>Mã chứng từ <input required value={code} onChange={(event) => setCode(event.target.value)} /></label>
          <label>Số lượng ({selected?.base_unit ?? "đơn vị gốc"}) <input type="number" min="0.0001" step="0.0001" required value={quantity} onChange={(event) => setQuantity(event.target.value)} /></label>
          <button disabled={busy || loading || balances.length === 0}>Tạo và ghi sổ</button>
        </form>
      </section>}

      <section aria-labelledby="count-title">
        <h2 id="count-title">Kiểm kê và bổ sung</h2>
        {role === "TK" && <form onSubmit={submitCount}>
          <label>
            Kho và lô kiểm kê
            <select aria-label="Kho và lô kiểm kê" value={position} onChange={(event) => setPosition(event.target.value)} required>
              {balances.map((row) => <option key={positionKey(row)} value={positionKey(row)}>{row.warehouse_code} / {row.material_code} / {row.lot_code}</option>)}
            </select>
          </label>
          <label>Số đếm thực tế ({selected?.base_unit ?? "đơn vị gốc"}) <input aria-label="Số đếm thực tế" type="number" min="0" step="0.0001" required value={actual} onChange={(event) => setActual(event.target.value)} /></label>
          <button disabled={busy || loading || balances.length === 0}>Lưu kiểm kê chờ duyệt</button>
        </form>}
        {role === "TK" && <form onSubmit={submitReplenishment}>
          <label>Số lượng đề nghị bổ sung ({selected?.base_unit ?? "đơn vị gốc"}) <input aria-label="Số lượng đề nghị bổ sung" type="number" min="0.0001" step="0.0001" required value={replenishmentQuantity} onChange={(event) => setReplenishmentQuantity(event.target.value)} /></label>
          <button disabled={busy || loading || balances.length === 0}>Tạo đề nghị bổ sung</button>
        </form>}
        {(role === "TK" || role === "QL") && <>
          <h3>Phiếu kiểm kê</h3>
          {counts.length === 0 ? <p>Không có phiếu kiểm kê.</p> : (
            <ul>
              {counts.map((count) => (
                <li key={count.id}>
                  {count.id}: sổ {count.expected}, đếm {count.actual}, lệch {count.difference} · {count.state}
                  {count.state === "stale" && <p>Phiếu cũ; hãy kiểm kê lại trước khi duyệt.</p>}
                  {count.decision_reason && ` · ${count.decision_reason}`}
                  {role === "QL" && count.state === "pending" && (
                    <button disabled={busy} onClick={() => void approveCount(count.id)}>Duyệt điều chỉnh</button>
                  )}
                  {role === "QL" && (count.state === "pending" || count.state === "stale") && <>
                    <label>
                      Lý do từ chối {count.id}
                      <input
                        required
                        value={rejectionReasons[count.id] ?? ""}
                        onChange={(event) => setRejectionReasons((current) => ({
                          ...current,
                          [count.id]: event.target.value,
                        }))}
                      />
                    </label>
                    <button
                      disabled={busy || !rejectionReasons[count.id]?.trim()}
                      onClick={() => void rejectCount(count.id)}
                    >Từ chối</button>
                  </>}
                </li>
              ))}
            </ul>
          )}
        </>}
      </section>
    </main>
  );
}
