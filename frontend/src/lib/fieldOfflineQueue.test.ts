import { describe, expect, it } from "vitest";

import { FieldOfflineQueue, type OfflineOperation, type OfflinePackage } from "./fieldOfflineQueue";

class MockStorage {
  values = new Map<string, string>();
  getItem(key: string) { return this.values.get(key) ?? null; }
  setItem(key: string, value: string) { this.values.set(key, value); }
  removeItem(key: string) { this.values.delete(key); }
}

const downloaded: OfflinePackage = {
  site_id: "site-a",
  user_id: "worker-a",
  client_id: "device-a",
  generated_at: "2026-12-31T09:00:00Z",
  assignments: [
    { id: "assignment-a", order_id: "order-a", zone_id: "zone-a", ver: 7, state: "assigned", response_note: null, title: "Sảnh chính", due_at: null },
  ],
};

const operation = (opId: string, kind: OfflineOperation["kind"] = "checkin"): OfflineOperation => ({
  op_id: opId,
  assignment_id: "assignment-a",
  base_ver: 7,
  kind,
  payload: { checkpoint_code: "QR-A" },
  happened_at: "2026-12-31T09:00:00Z",
});

describe("FieldOfflineQueue", () => {
  it("persists downloaded work and pending operations through localStorage", () => {
    const storage = new MockStorage();
    const queue = new FieldOfflineQueue(storage, "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("op-a"));

    const reopened = new FieldOfflineQueue(storage, "field-test");
    expect(reopened.getSnapshot().package?.assignments[0].id).toBe("assignment-a");
    expect(reopened.getSnapshot().operations[0].status).toBe("pending");
  });

  it("does not create drafts for work that was not in the downloaded package", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);

    expect(() => queue.enqueue({ ...operation("op-new"), assignment_id: "invented-assignment" }))
      .toThrow("được tải về thiết bị");
  });

  it("limits evidence drafts to eight operations per sync package", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    for (let index = 0; index < 8; index += 1) {
      queue.enqueue({ ...operation(`op-photo-${index}`, "evidence"), payload: { content_base64: "photo" } });
    }

    expect(() => queue.enqueue({ ...operation("op-photo-over-limit", "evidence"), payload: { content_base64: "photo" } }))
      .toThrow("tối đa 8 ảnh");
  });

  it("keeps one operation for the same idempotency key", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("op-a"));
    queue.enqueue(operation("op-a"));

    expect(queue.getSnapshot().operations).toHaveLength(1);
  });

  it("maps per-operation server results to sent, conflict, and rejected states", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("op-sent"));
    queue.enqueue(operation("op-conflict"));
    queue.enqueue(operation("op-rejected"));

    queue.mergeResults([
      { op_id: "op-sent", state: "accepted", reason: null, current_ver: 7, replayed: false },
      { op_id: "op-conflict", state: "conflict", reason: "version changed", current_ver: 8, replayed: false },
      { op_id: "op-rejected", state: "rejected", reason: "grant expired", current_ver: null, replayed: false },
    ]);

    expect(queue.getSnapshot().operations.map((row) => row.status)).toEqual(["sent", "conflict", "rejected"]);
    expect(queue.getSnapshot().operations[1].reason).toBe("version changed");
    expect(queue.getSnapshot().operations[1].payload).toEqual({ checkpoint_code: "QR-A" });
    expect(queue.getSnapshot().operations[2].payload).toEqual({ checkpoint_code: "QR-A" });
  });

  it("keeps rejected payloads and can retry them with a fresh id and current version", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue({ ...operation("op-photo"), kind: "evidence", payload: { content_base64: "private-photo" } });
    queue.mergeResults([
      { op_id: "op-photo", state: "rejected", reason: "operation time predates package", current_ver: 9, replayed: false },
    ]);
    const randomUUID = vi.spyOn(globalThis.crypto, "randomUUID").mockReturnValue("00000000-0000-4000-8000-0000000000aa");

    const retried = queue.retry("op-photo");

    expect(retried.op_id).toBe("00000000-0000-4000-8000-0000000000aa");
    expect(retried.base_ver).toBe(9);
    expect(retried.payload).toEqual({ content_base64: "private-photo" });
    expect(retried.status).toBe("pending");
    expect(queue.pending().map((row) => row.op_id)).toEqual(["00000000-0000-4000-8000-0000000000aa"]);
    randomUUID.mockRestore();
  });

  it("allows an explicit discard of a rejected draft", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("op-rejected"));
    queue.mergeResults([
      { op_id: "op-rejected", state: "rejected", reason: "business rule", current_ver: null, replayed: false },
    ]);

    queue.discard("op-rejected");

    expect(queue.getSnapshot().operations).toEqual([]);
  });

  it("keeps deferred operations pending for a later retry", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("op-deferred"));
    queue.mergeResults([
      { op_id: "op-deferred", state: "deferred", code: "dependency_unavailable", reason: "try again", current_ver: null, replayed: false },
    ]);

    expect(queue.pending().map((row) => row.op_id)).toEqual(["op-deferred"]);
    expect(queue.getSnapshot().operations[0].reason).toBe("try again");
  });

  it("resets old account and site data when a different device package is installed", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("old-op"));
    queue.installPackage({ ...downloaded, site_id: "site-b", client_id: "device-b" });

    expect(queue.getSnapshot().operations).toEqual([]);
    expect(queue.getSnapshot().package?.site_id).toBe("site-b");
  });

  it("clears another account's local drafts even when the device and site stay the same", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("old-account-op"));
    queue.installPackage({ ...downloaded, user_id: "worker-b" });

    expect(queue.getSnapshot().operations).toEqual([]);
  });

  it("advances the local expected version after queued accepts, and stops at conflict", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("op-accept-1", "accept"));
    expect(queue.nextBaseVersion("assignment-a")).toBe(8);
    queue.enqueue({ ...operation("op-accept-2", "accept"), base_ver: 8 });
    queue.mergeResults([
      { op_id: "op-accept-1", state: "conflict", reason: "version changed", current_ver: 9, replayed: false },
    ]);

    expect(queue.nextBaseVersion("assignment-a")).toBe(8);
  });

  it("uses the refreshed server version after an offline accept has synced", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("op-accept", "accept"));
    queue.mergeResults([
      { op_id: "op-accept", state: "accepted", reason: null, current_ver: 8, replayed: false },
    ]);
    queue.installPackage({
      ...downloaded,
      assignments: [{ ...downloaded.assignments[0], ver: 8, state: "accepted" }],
    });

    const checkin = { ...operation("op-checkin"), base_ver: queue.nextBaseVersion("assignment-a") };
    queue.enqueue(checkin);

    expect(checkin.base_ver).toBe(8);
    expect(queue.pending().map((row) => row.op_id)).toEqual(["op-checkin"]);
  });

  it("removes work and evidence payloads when the server reports revoked access but keeps status receipts", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue({ ...operation("op-photo", "evidence"), payload: { content_base64: "private-image" } });
    queue.mergeResults([
      { op_id: "op-photo", state: "rejected", reason: "worker grant is no longer active", current_ver: null, replayed: false },
    ]);
    queue.clearSensitiveData();

    expect(queue.getSnapshot().package).toBeNull();
    expect(queue.getSnapshot().operations[0].payload).toEqual({});
    expect(queue.getSnapshot().operations[0].status).toBe("rejected");
  });

  it("marks pending operations rejected when clearing sensitive data", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue({ ...operation("pending-private-photo", "evidence"), payload: { content_base64: "photo" } });
    queue.clearSensitiveData();

    expect(queue.pending()).toEqual([]);
    expect(queue.getSnapshot().operations[0].status).toBe("rejected");
    expect(queue.getSnapshot().operations[0].payload).toEqual({});
  });

  it("drops operation payloads as soon as the server returns a final receipt", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue({ ...operation("uploaded-photo", "evidence"), payload: { content_base64: "photo" } });
    queue.mergeResults([
      { op_id: "uploaded-photo", state: "accepted", reason: null, current_ver: null, replayed: false },
    ]);

    expect(queue.getSnapshot().operations[0].status).toBe("sent");
    expect(queue.getSnapshot().operations[0].payload).toEqual({});
    expect(queue.getSnapshot().package?.assignments[0].ver).toBe(7);
  });

  it("updates the package version when an accepted operation advances the server version", () => {
    const queue = new FieldOfflineQueue(new MockStorage(), "field-test");
    queue.installPackage(downloaded);
    queue.enqueue(operation("op-accept", "accept"));
    queue.mergeResults([
      { op_id: "op-accept", state: "accepted", reason: null, current_ver: 8, replayed: false },
    ]);

    expect(queue.getSnapshot().package?.assignments[0].ver).toBe(8);
    expect(queue.nextBaseVersion("assignment-a")).toBe(8);
  });

  it("handles localStorage quota failures and never leaves a photo pending", () => {
    class QuotaStorage extends MockStorage {
      failNextWrite = false;
      setItem(key: string, value: string) {
        if (this.failNextWrite) {
          this.failNextWrite = false;
          throw new DOMException("storage full", "QuotaExceededError");
        }
        super.setItem(key, value);
      }
    }
    const storage = new QuotaStorage();
    const queue = new FieldOfflineQueue(storage, "field-test");
    queue.installPackage(downloaded);
    storage.failNextWrite = true;

    expect(() => queue.enqueue({
      ...operation("quota-photo", "evidence"), payload: { content_base64: "private-photo" },
    })).toThrow("hết dung lượng");
    expect(queue.pending()).toEqual([]);
    expect(queue.getSnapshot().operations[0].payload).toEqual({});
    expect(storage.values.get("field-test")).not.toContain("private-photo");
  });
});
