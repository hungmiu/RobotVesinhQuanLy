import { useCallback, useEffect, useState } from "react";

import { api } from "../api";
import { useAuth } from "../auth";

type Dashboard = {
  site_id: string;
  sampled_at: string;
  tickets: Record<string, number>;
  open_alerts: number;
  stale_sources: number;
  low_stock: number;
  faulty_robots: number;
};
type Alert = {
  id: string;
  site_id: string;
  rule_id: string;
  fingerprint: string;
  first_at: string;
  last_at: string;
  count: number;
  state: string;
  ack_due: string;
  ack_overdue: boolean;
  owner_id: string | null;
};
type AlertAck = Alert & { received_at: string };

const CAN_ACK = new Set(["VH", "VS", "QL", "GS", "KT", "HT"]);
const DASHBOARD_ROLES = new Set(["QL", "GS", "HD", "KT", "HT"]);
const INTERNAL_ALERT_ROLES = new Set(["VH", "VS", "QL", "GS", "KT", "HT"]);

export default function Operations() {
  const { role } = useAuth();
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyAlert, setBusyAlert] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const reload = useCallback(async () => {
    setLoading(true);
    try {
      const summary = role && DASHBOARD_ROLES.has(role)
        ? await api<Dashboard>("/operations/dashboard")
        : null;
      const alertRows = role && INTERNAL_ALERT_ROLES.has(role)
        ? await api<Alert[]>("/operations/alerts")
        : [];
      setDashboard(summary);
      setAlerts(alertRows);
      setMessage(role && !DASHBOARD_ROLES.has(role)
        ? INTERNAL_ALERT_ROLES.has(role)
          ? "Vai trò của bạn chỉ xem cảnh báo được giao."
          : "Vai trò hiện tại không có quyền xem dữ liệu giám sát."
        : "");
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tải được dữ liệu giám sát.");
    } finally {
      setLoading(false);
    }
  }, [role]);

  useEffect(() => {
    void reload();
  }, [reload]);

  async function acknowledge(alertId: string) {
    setBusyAlert(alertId);
    setError("");
    setMessage("");
    try {
      const received = await api<AlertAck>(`/operations/alerts/${alertId}/ack`, { method: "POST" });
      setAlerts((current) => current.map((alert) => alert.id === alertId ? received : alert));
      setMessage("Đã nhận cảnh báo.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không nhận được cảnh báo.");
    } finally {
      setBusyAlert("");
    }
  }

  return (
    <section>
      <h1>03. Giám sát tập trung</h1>
      {loading && <p role="status">Đang tải dữ liệu giám sát…</p>}
      {error && <p role="alert">{error}</p>}
      {message && <p role="status">{message}</p>}
      {dashboard && (
        <section aria-label="Tổng quan vận hành">
          <h2>Tổng quan vận hành</h2>
          <p>Phiếu đến hạn: {dashboard.tickets.due ?? 0}</p>
          <p>Phiếu chưa giao: {dashboard.tickets.unassigned ?? 0}</p>
          <p>Phiếu quá hạn: {dashboard.tickets.overdue ?? 0}</p>
          <p>Phiếu đã đóng: {dashboard.tickets.closed ?? 0}</p>
          <p>Cảnh báo đang mở: {dashboard.open_alerts}</p>
          <p>Nguồn dữ liệu quá hạn: {dashboard.stale_sources}</p>
          <p>Tồn kho thấp: {dashboard.low_stock}</p>
          <p>Robot có lỗi: {dashboard.faulty_robots}</p>
          <small>Chốt lúc {new Date(dashboard.sampled_at).toLocaleString()}</small>
        </section>
      )}
      {role && INTERNAL_ALERT_ROLES.has(role) && (
        <section aria-label="Danh sách cảnh báo">
          <h2>Cảnh báo</h2>
          {alerts.length === 0 && !loading && <p>Không có cảnh báo đang ghi nhận.</p>}
          <ul>
            {alerts.map((alert) => (
              <li key={alert.id}>
                <span>
                  {alert.fingerprint} · {alert.count} tín hiệu · {alert.state}
                  {alert.ack_overdue && " · Quá hạn xác nhận"}
                </span>
                {CAN_ACK.has(role) && alert.state === "open" && (
                  <button disabled={busyAlert === alert.id} onClick={() => void acknowledge(alert.id)}>
                    {busyAlert === alert.id ? "Đang nhận…" : "Nhận cảnh báo"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}
