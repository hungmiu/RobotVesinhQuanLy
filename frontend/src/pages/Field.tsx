import { useEffect, useMemo, useRef, useState, type ChangeEvent } from "react";

import { ApiError, apiErrorFromResponse, api } from "../api";
import { useAuth } from "../auth";
import { FieldOfflineQueue, type FieldAssignment, type OfflineOperation, type OfflinePackage, type QueueSnapshot } from "../lib/fieldOfflineQueue";

type Checkin = { id: string; assignment_id: string; checkpoint_id: string; at: string; method: string };
type Evidence = { id: string; assignment_id: string; digest: string; size_bytes: number; mime: string; state: string };
type SyncResponse = {
  client_id: string;
  results: { op_id: string; state: "accepted" | "conflict" | "rejected" | "deferred"; reason: string | null; current_ver: number | null; replayed: boolean; code?: string | null }[];
};

const statusText = { pending: "Chờ gửi", sent: "Đã gửi", conflict: "Xung đột", rejected: "Bị từ chối" } as const;
const offlineImageLimit = 1_500_000;

export default function Field() {
  const { userId, logout } = useAuth();
  const queueRef = useRef<FieldOfflineQueue | null>(null);
  if (!queueRef.current) {
    const localQueue = new FieldOfflineQueue(window.localStorage);
    const savedUserId = localQueue.getSnapshot().package?.user_id;
    if (!userId || !savedUserId || savedUserId !== userId) localQueue.clear();
    queueRef.current = localQueue;
  }
  const queue = queueRef.current;
  const [snapshot, setSnapshot] = useState<QueueSnapshot>(() => queue.getSnapshot());
  const [online, setOnline] = useState(() => navigator.onLine);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [checkpointCodes, setCheckpointCodes] = useState<Record<string, string>>({});
  const [reasons, setReasons] = useState<Record<string, string>>({});

  const assignments = snapshot.package?.assignments ?? [];
  const pendingCount = snapshot.operations.filter((row) => row.status === "pending").length;
  const packageTime = useMemo(() => snapshot.package?.generated_at
    ? new Date(snapshot.package.generated_at).toLocaleString()
    : "", [snapshot.package?.generated_at]);

  async function refreshPackage() {
    setLoading(true);
    try {
      const downloaded = await api<OfflinePackage>("/field/offline/package");
      if (!userId || downloaded.user_id !== userId) {
        queue.clear();
        setSnapshot(queue.getSnapshot());
        setError("Gói việc thuộc tài khoản khác nên đã được xóa khỏi thiết bị.");
        return;
      }
      queue.installPackage(downloaded);
      setSnapshot(queue.getSnapshot());
      setError("");
      setMessage("Gói việc đã xác thực và lưu trên thiết bị.");
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.code === "access_revoked")) {
        queue.clear();
        if (err.status === 401) logout();
        setSnapshot(queue.getSnapshot());
        setError("Quyền truy cập đã thay đổi. Dữ liệu hiện trường đã lưu trên thiết bị đã được xóa.");
      } else {
        setSnapshot(queue.getSnapshot());
        if (!queue.getSnapshot().package) {
          setError(err instanceof Error ? `Không tải được gói việc: ${err.message}` : "Không tải được gói việc.");
        } else {
          setMessage("Đang dùng gói việc đã tải trước đó. Thao tác mới sẽ chờ kết nối.");
        }
      }
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refreshPackage();
    const onlineHandler = () => {
      setOnline(true);
      void refreshPackage();
    };
    const offlineHandler = () => setOnline(false);
    window.addEventListener("online", onlineHandler);
    window.addEventListener("offline", offlineHandler);
    return () => {
      window.removeEventListener("online", onlineHandler);
      window.removeEventListener("offline", offlineHandler);
    };
    // Initial package fetch and browser connection events own this lifecycle.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function saveQueue() {
    setSnapshot(queue.getSnapshot());
  }

  function enqueue(assignment: FieldAssignment, kind: OfflineOperation["kind"], payload: Record<string, unknown>) {
    const operation: OfflineOperation = {
      op_id: crypto.randomUUID(),
      assignment_id: assignment.id,
      base_ver: queue.nextBaseVersion(assignment.id),
      kind,
      payload,
      happened_at: new Date().toISOString(),
    };
    queue.enqueue(operation);
    saveQueue();
    return operation;
  }

  async function respond(assignment: FieldAssignment, decision: "accepted" | "rejected") {
    const reason = reasons[assignment.id]?.trim() ?? "";
    if (decision === "rejected" && !reason) {
      setError("Khi từ chối việc, hãy ghi lý do để quản lý giao lại.");
      return;
    }
    setBusy(assignment.id);
    setError("");
    setMessage("");
    try {
      if (online) {
        const updated = await api<FieldAssignment>(`/field/assignments/${assignment.id}/response`, {
          method: "POST",
          body: JSON.stringify({ decision, expected_ver: assignment.ver, reason: reason || null }),
        });
        updateAssignment(updated);
        setMessage(decision === "accepted" ? "Đã nhận phần việc." : "Đã từ chối và gửi lý do cho quản lý.");
      } else {
        enqueue(assignment, decision === "accepted" ? "accept" : "reject", reason ? { reason } : {});
        setSnapshot((current) => ({
          ...current,
          package: current.package ? {
            ...current.package,
            assignments: current.package.assignments.map((row) => row.id === assignment.id
              ? { ...row, state: decision, ver: queue.nextBaseVersion(row.id) - 1, response_note: reason || null }
              : row),
          } : null,
        }));
        setMessage("Đã lưu nháp trên thiết bị. Sẽ gửi khi có kết nối.");
      }
    } catch (err) {
      setActionError(err, "Không lưu được phản hồi.");
    } finally {
      setBusy("");
    }
  }

  async function confirmZone(assignment: FieldAssignment) {
    const checkpointCode = checkpointCodes[assignment.id]?.trim();
    if (!checkpointCode) {
      setError("Nhập mã QR của khu vực.");
      return;
    }
    setBusy(assignment.id);
    setError("");
    try {
      if (online) {
        const result = await api<Checkin>(`/field/assignments/${assignment.id}/checkins`, {
          method: "POST", body: JSON.stringify({ checkpoint_code: checkpointCode }),
        });
        setMessage(`Đã xác nhận khu vực lúc ${new Date(result.at).toLocaleTimeString()}.`);
      } else {
        enqueue(assignment, "checkin", { checkpoint_code: checkpointCode });
        setMessage("Đã lưu nháp xác nhận khu vực trên thiết bị.");
      }
    } catch (err) {
      setActionError(err, "Không xác nhận được khu vực.");
    } finally {
      setBusy("");
    }
  }

  async function uploadEvidence(assignment: FieldAssignment, event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    setBusy(assignment.id);
    setError("");
    try {
      const idempotencyKey = crypto.randomUUID();
      const capturedAt = new Date().toISOString();
      if (online) {
        const query = new URLSearchParams({ kind: "after", captured_at: capturedAt });
        const response = await fetch(`/api/field/assignments/${assignment.id}/evidence?${query}`, {
          method: "POST",
          headers: { "Content-Type": file.type, "Idempotency-Key": idempotencyKey },
          body: file,
        });
        if (!response.ok) throw apiErrorFromResponse(response.status, await response.text());
        const stored = await response.json() as Evidence;
        setMessage(`Đã gửi ảnh ${stored.digest.slice(0, 12)} · ${stored.size_bytes} byte.`);
      } else {
        if (file.size > offlineImageLimit) throw new Error("Ảnh ngoại tuyến tối đa 1,5 MB để lưu an toàn trên thiết bị.");
        const contentBase64 = await bytesToBase64(await file.arrayBuffer());
        enqueue(assignment, "evidence", {
          content_base64: contentBase64,
          content_type: file.type,
          evidence_kind: "after",
        });
        setMessage("Ảnh đã lưu trong hàng đợi ngoại tuyến. Máy chủ sẽ kiểm tra lại tệp khi đồng bộ.");
      }
    } catch (err) {
      setActionError(err, "Không lưu được ảnh bằng chứng.");
    } finally {
      setBusy("");
    }
  }

  async function syncQueue() {
    const currentPackage = queue.getSnapshot().package;
    const pending = queue.pending();
    if (!currentPackage || pending.length === 0) return;
    setBusy("sync");
    setError("");
    setMessage("");
    try {
      const response = await api<SyncResponse>("/field/offline/sync", {
        method: "POST",
        body: JSON.stringify({
          client_id: currentPackage.client_id,
          operations: [...pending]
            .sort((left, right) => Date.parse(left.happened_at) - Date.parse(right.happened_at))
            .map(({ status: _status, reason: _reason, current_ver: _currentVer, ...operation }) => operation),
        }),
      });
      queue.mergeResults(response.results);
      const accessRevoked = response.results.some((result) => result.code === "access_revoked");
      if (accessRevoked) queue.clearSensitiveData();
      setSnapshot(queue.getSnapshot());
      setMessage(accessRevoked
        ? "Quyền hoặc phân công đã thay đổi. Dữ liệu công việc và ảnh cục bộ đã được xóa; chỉ còn biên nhận trạng thái."
        : response.results.some((result) => result.state === "deferred")
          ? "Một số thao tác tạm hoãn do dịch vụ phụ thuộc chưa sẵn sàng. Các thao tác này vẫn chờ gửi để thử lại."
          : `Đã nhận kết quả cho ${response.results.length} thao tác.`);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 401 || err.code === "access_revoked")) {
        queue.clear();
        if (err.status === 401) logout();
        setSnapshot(queue.getSnapshot());
      }
      setError(err instanceof Error ? err.message : "Không đồng bộ được hàng đợi.");
    } finally {
      setBusy("");
    }
  }

  function updateAssignment(updated: FieldAssignment) {
    const currentPackage = queue.getSnapshot().package;
    if (!currentPackage) return;
    queue.installPackage({
      ...currentPackage,
      assignments: currentPackage.assignments.map((row) => row.id === updated.id ? updated : row),
    });
    saveQueue();
  }

  function retryOperation(opId: string) {
    try {
      queue.retry(opId);
      setSnapshot(queue.getSnapshot());
      setMessage("Thao tác được tạo lại và sẽ gửi khi bạn đồng bộ.");
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không tạo lại được thao tác.");
    }
  }

  function discardOperation(opId: string) {
    queue.discard(opId);
    setSnapshot(queue.getSnapshot());
  }

  function setActionError(err: unknown, fallback: string) {
    if (err instanceof ApiError && (err.status === 401 || err.code === "access_revoked")) {
      queue.clear();
      if (err.status === 401) logout();
      setSnapshot(queue.getSnapshot());
      setError("Quyền truy cập đã thay đổi. Dữ liệu hiện trường đã lưu trên thiết bị đã được xóa.");
      return;
    }
    setSnapshot(queue.getSnapshot());
    setError(err instanceof Error ? err.message : fallback);
  }

  return (
    <main className="field-page">
      <header className="field-header">
        <div>
          <p className="field-eyebrow">04 · Ứng dụng hiện trường</p>
          <h1>Việc của tôi</h1>
          <p>{online ? "Đang có kết nối" : "Mất kết nối · thao tác được lưu trên thiết bị"}</p>
        </div>
        <button className="field-button field-button-secondary" onClick={() => void refreshPackage()} disabled={loading || !online}>
          {loading ? "Đang tải…" : "Tải gói việc"}
        </button>
      </header>
      {error && <p role="alert" className="field-alert field-alert-error">{error}</p>}
      {message && <p role="status" className="field-alert">{message}</p>}
      {snapshot.package && <p className="field-package-time">Gói trên thiết bị · cập nhật {packageTime}</p>}
      {!snapshot.package && !loading && <p>Chưa có gói việc ngoại tuyến. Kết nối mạng để tải phần việc được giao.</p>}

      <section className="field-sync-panel" aria-label="Đồng bộ ngoại tuyến">
        <div>
          <strong>{pendingCount} thao tác chờ gửi</strong>
          <p>Các thao tác xung đột hoặc bị từ chối vẫn được giữ để đối chiếu.</p>
        </div>
        <button className="field-button" onClick={() => void syncQueue()} disabled={!online || pendingCount === 0 || busy === "sync"}>
          {busy === "sync" ? "Đang đồng bộ…" : "Đồng bộ ngay"}
        </button>
      </section>

      <section className="field-task-list" aria-label="Danh sách phần việc">
        {loading && !assignments.length && <p role="status">Đang tải phần việc…</p>}
        {!loading && assignments.length === 0 && <p>Không có phần việc trong gói đã tải.</p>}
        {assignments.map((assignment) => {
          const canWork = assignment.state === "accepted" || assignment.state === "active";
          const responseClosed = canWork || assignment.state === "rejected";
          return (
            <article className="field-task-card" key={assignment.id}>
              <header>
                <div>
                  <h2>{assignment.title}</h2>
                  <p>Phiếu {assignment.order_id.slice(0, 8)} · Vùng {assignment.zone_id.slice(0, 8)}</p>
                </div>
                <span className={`field-state field-state-${assignment.state}`}>{assignment.state}</span>
              </header>
              {assignment.due_at && <p>Hạn {new Date(assignment.due_at).toLocaleString()}</p>}
              {!responseClosed && <div className="field-actions">
                <button className="field-button" onClick={() => void respond(assignment, "accepted")} disabled={busy === assignment.id}>Nhận việc</button>
                <label className="field-reason-label">Lý do từ chối
                  <input
                    value={reasons[assignment.id] ?? ""}
                    onChange={(event) => setReasons((current) => ({ ...current, [assignment.id]: event.target.value }))}
                    maxLength={1000}
                  />
                </label>
                <button className="field-button field-button-secondary" onClick={() => void respond(assignment, "rejected")} disabled={busy === assignment.id}>Từ chối việc</button>
              </div>}
              {canWork && <div className="field-actions">
                <label>Mã QR khu vực
                  <input
                    value={checkpointCodes[assignment.id] ?? ""}
                    onChange={(event) => setCheckpointCodes((current) => ({ ...current, [assignment.id]: event.target.value }))}
                    placeholder="Quét hoặc nhập mã QR"
                    autoComplete="off"
                  />
                </label>
                <button className="field-button" onClick={() => void confirmZone(assignment)} disabled={busy === assignment.id}>Xác nhận khu vực</button>
                <label className="field-file-label">Gửi ảnh bằng chứng
                  <input type="file" accept="image/jpeg,image/png,image/webp" onChange={(event) => void uploadEvidence(assignment, event)} disabled={busy === assignment.id} />
                </label>
              </div>}
              {assignment.state === "rejected" && <p>Đã từ chối · chờ quản lý giao lại.</p>}
            </article>
          );
        })}
      </section>

      <section className="field-queue" aria-label="Trạng thái đồng bộ">
        <h2>Trạng thái đồng bộ</h2>
        {snapshot.operations.length === 0 && <p>Chưa có thao tác ngoại tuyến.</p>}
        <ul>
          {snapshot.operations.map((operation) => (
            <li key={operation.op_id} className={`field-queue-row field-queue-${operation.status}`}>
              <span>{operation.kind} · {operation.assignment_id.slice(0, 8)}</span>
              <strong>{statusText[operation.status]}</strong>
              {operation.reason && <small>{operation.reason}</small>}
              {operation.status === "conflict" && operation.current_ver !== null && <small>Phiên bản máy chủ: {operation.current_ver}</small>}
              {(operation.status === "conflict" || operation.status === "rejected") && <div className="field-queue-actions">
                <button className="field-button" onClick={() => retryOperation(operation.op_id)}>Gửi lại</button>
                <button className="field-button field-button-secondary" onClick={() => discardOperation(operation.op_id)}>Bỏ</button>
              </div>}
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}

async function bytesToBase64(buffer: ArrayBuffer): Promise<string> {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  const chunk = 0x8000;
  for (let offset = 0; offset < bytes.length; offset += chunk) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunk));
  }
  return btoa(binary);
}
