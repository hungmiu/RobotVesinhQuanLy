export type OfflineOperationKind = "accept" | "reject" | "checkin" | "evidence";
export type QueueStatus = "pending" | "sent" | "conflict" | "rejected";

export interface FieldAssignment {
  id: string;
  order_id: string;
  zone_id: string;
  ver: number;
  state: string;
  response_note: string | null;
  due_at: string | null;
  title: string;
}

export interface OfflinePackage {
  site_id: string;
  user_id: string;
  client_id: string;
  generated_at: string;
  assignments: FieldAssignment[];
}

export interface OfflineOperation {
  op_id: string;
  assignment_id: string;
  base_ver: number;
  kind: OfflineOperationKind;
  payload: Record<string, unknown>;
  happened_at: string;
}

export interface SyncResult {
  op_id: string;
  state: "accepted" | "conflict" | "rejected" | "deferred";
  reason: string | null;
  current_ver: number | null;
  replayed: boolean;
  code?: string | null;
}

export interface QueuedOperation extends OfflineOperation {
  status: QueueStatus;
  reason: string | null;
  current_ver: number | null;
}

export interface QueueSnapshot {
  package: OfflinePackage | null;
  operations: QueuedOperation[];
}

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

const emptySnapshot = (): QueueSnapshot => ({ package: null, operations: [] });
const defaultStorageKey = "vclean.field.offline.queue.v1";
const maxPendingEvidenceOperations = 8;

export function clearSavedFieldQueue(storage: StorageLike = window.localStorage): void {
  storage.removeItem(defaultStorageKey);
}

export class FieldOfflineQueue {
  private snapshot: QueueSnapshot;

  constructor(private readonly storage: StorageLike, private readonly key = defaultStorageKey) {
    this.snapshot = this.readStored();
  }

  getSnapshot(): QueueSnapshot {
    return structuredClone(this.snapshot);
  }

  installPackage(offlinePackage: OfflinePackage): void {
    if (!offlinePackage.client_id || !offlinePackage.site_id || !offlinePackage.user_id
      || !Array.isArray(offlinePackage.assignments)) {
      throw new Error("Gói việc ngoại tuyến không hợp lệ.");
    }
    const previous = this.snapshot.package;
    const sameScope = previous?.site_id === offlinePackage.site_id
      && previous.user_id === offlinePackage.user_id
      && previous.client_id === offlinePackage.client_id;
    const assignmentsById = new Map(offlinePackage.assignments.map((row) => [row.id, row]));
    this.snapshot = {
      package: structuredClone(offlinePackage),
      operations: sameScope ? this.snapshot.operations.filter((operation) => {
        if (operation.status !== "sent" || (operation.kind !== "accept" && operation.kind !== "reject")) return true;
        const refreshedAssignment = assignmentsById.get(operation.assignment_id);
        return !refreshedAssignment || refreshedAssignment.ver <= operation.base_ver;
      }) : [],
    };
    this.persist();
  }

  enqueue(operation: OfflineOperation): QueuedOperation {
    if (!this.snapshot.package?.assignments.some((row) => row.id === operation.assignment_id)) {
      throw new Error("Chỉ lưu nháp phần việc đã được tải về thiết bị.");
    }
    const existing = this.snapshot.operations.find((row) => row.op_id === operation.op_id);
    if (existing) {
      if (!sameOperation(existing, operation)) throw new Error("Khóa thao tác đã dùng cho nội dung khác.");
      return structuredClone(existing);
    }
    if (operation.kind === "evidence" && this.snapshot.operations.filter((row) =>
      row.kind === "evidence" && row.status === "pending",
    ).length >= maxPendingEvidenceOperations) {
      throw new Error("Mỗi lần đồng bộ lưu tối đa 8 ảnh bằng chứng.");
    }
    const queued: QueuedOperation = {
      ...structuredClone(operation), status: "pending", reason: null, current_ver: null,
    };
    this.snapshot.operations = [...this.snapshot.operations, queued];
    this.persist();
    return structuredClone(queued);
  }

  nextBaseVersion(assignmentId: string): number {
    const assignment = this.snapshot.package?.assignments.find((row) => row.id === assignmentId);
    if (!assignment) throw new Error("Phần việc chưa được tải về thiết bị.");
    const pendingResponses = this.snapshot.operations.filter((row) =>
      row.assignment_id === assignmentId
      && (row.kind === "accept" || row.kind === "reject")
      && row.status === "pending",
    ).length;
    return assignment.ver + pendingResponses;
  }

  mergeResults(results: SyncResult[]): void {
    const byId = new Map(results.map((result) => [result.op_id, result]));
    this.snapshot.operations = this.snapshot.operations.map((operation) => {
      const result = byId.get(operation.op_id);
      if (!result) return operation;
      if (result.state === "deferred") {
        return { ...operation, reason: result.reason, current_ver: result.current_ver };
      }
      return {
        ...operation,
        status: result.state === "accepted" ? "sent" : result.state,
        reason: result.reason,
        current_ver: result.current_ver,
        payload: result.state === "accepted" ? {} : operation.payload,
      };
    });
    if (this.snapshot.package) {
      this.snapshot.package = {
        ...this.snapshot.package,
        assignments: this.snapshot.package.assignments.map((assignment) => {
          const acceptedVersion = results.find((result) =>
            result.state === "accepted" && result.current_ver !== null
            && this.snapshot.operations.some((operation) =>
              operation.op_id === result.op_id && operation.assignment_id === assignment.id,
            ),
          )?.current_ver;
          return acceptedVersion === undefined || acceptedVersion === null
            ? assignment
            : { ...assignment, ver: acceptedVersion };
        }),
      };
    }
    this.persist();
  }

  retry(opId: string): QueuedOperation {
    const index = this.snapshot.operations.findIndex((operation) => operation.op_id === opId);
    const rejected = this.snapshot.operations[index];
    if (!rejected || (rejected.status !== "conflict" && rejected.status !== "rejected")) {
      throw new Error("Chỉ có thể gửi lại thao tác bị từ chối hoặc xung đột.");
    }
    const assignment = this.snapshot.package?.assignments.find((row) => row.id === rejected.assignment_id);
    if (!assignment) throw new Error("Phần việc chưa được tải về thiết bị.");
    const retried: QueuedOperation = {
      ...structuredClone(rejected),
      op_id: crypto.randomUUID(),
      base_ver: rejected.current_ver ?? assignment.ver,
      status: "pending",
      reason: null,
      current_ver: null,
    };
    this.snapshot.operations = this.snapshot.operations.map((row, rowIndex) => rowIndex === index ? retried : row);
    this.persist();
    return structuredClone(retried);
  }

  discard(opId: string): void {
    this.snapshot.operations = this.snapshot.operations.filter((operation) => operation.op_id !== opId);
    this.persist();
  }

  pending(): QueuedOperation[] {
    return this.snapshot.operations.filter((operation) => operation.status === "pending").map((row) => structuredClone(row));
  }

  clear(): void {
    this.snapshot = emptySnapshot();
    this.storage.removeItem(this.key);
  }

  clearSensitiveData(): void {
    this.snapshot = {
      package: null,
      operations: this.snapshot.operations.map((operation) => ({
        ...operation,
        status: operation.status === "pending" ? "rejected" : operation.status,
        reason: operation.status === "pending" ? "Bản nháp đã bị xóa để bảo vệ dữ liệu nhạy cảm." : operation.reason,
        payload: {},
      })),
    };
    this.persist();
  }

  private readStored(): QueueSnapshot {
    const raw = this.storage.getItem(this.key);
    if (!raw) return emptySnapshot();
    try {
      const value = JSON.parse(raw) as Partial<QueueSnapshot>;
      if (!Array.isArray(value.operations)) return emptySnapshot();
      return {
        package: value.package ?? null,
        operations: value.operations.filter(isQueuedOperation),
      };
    } catch {
      return emptySnapshot();
    }
  }

  private persist(): void {
    try {
      this.storage.setItem(this.key, JSON.stringify(this.snapshot));
    } catch (error) {
      if (!isQuotaExceededError(error)) throw error;
      const safeMessage = "Thiết bị hết dung lượng, ảnh chưa được lưu.";
      this.snapshot = {
        package: this.snapshot.package,
        operations: this.snapshot.operations.map((operation) => operation.kind === "evidence" && operation.status === "pending"
          ? { ...operation, status: "rejected", reason: safeMessage, payload: {} }
          : operation),
      };
      try {
        this.storage.setItem(this.key, JSON.stringify(this.snapshot));
      } catch {
        try {
          this.storage.removeItem(this.key);
        } catch {
          // The storage is full or unavailable; discard the in-memory copy too.
        }
        this.snapshot = emptySnapshot();
      }
      throw new Error(safeMessage);
    }
  }
}

function isQuotaExceededError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const value = error as { name?: unknown; code?: unknown };
  return value.name === "QuotaExceededError" || value.code === 22 || value.code === 1014;
}

function isQueuedOperation(value: unknown): value is QueuedOperation {
  if (!value || typeof value !== "object") return false;
  const row = value as Partial<QueuedOperation>;
  return typeof row.op_id === "string"
    && typeof row.assignment_id === "string"
    && typeof row.base_ver === "number"
    && ["accept", "reject", "checkin", "evidence"].includes(row.kind ?? "")
    && ["pending", "sent", "conflict", "rejected"].includes(row.status ?? "");
}

function sameOperation(existing: OfflineOperation, candidate: OfflineOperation): boolean {
  return existing.assignment_id === candidate.assignment_id
    && existing.base_ver === candidate.base_ver
    && existing.kind === candidate.kind
    && existing.happened_at === candidate.happened_at
    && JSON.stringify(existing.payload) === JSON.stringify(candidate.payload);
}
