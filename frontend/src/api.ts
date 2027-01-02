import { clearAuthSession, readAuthSession } from "./session";
import { clearSavedFieldQueue } from "./lib/fieldOfflineQueue";

export const SESSION_EXPIRED_EVENT = "vclean:session-expired";
export const PERMISSIONS_STALE_EVENT = "vclean:permissions-stale";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code: string | null = null,
    public sessionExpiryExempt = false,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function apiErrorFromResponse(
  status: number,
  raw: string,
  request?: { path: string; method?: string },
): ApiError {
  let message = raw || `HTTP ${status}`;
  let code: string | null = null;
  try {
    const payload = JSON.parse(raw) as { code?: unknown; message?: unknown; detail?: unknown };
    const detail = payload.detail && typeof payload.detail === "object" && !Array.isArray(payload.detail)
      ? payload.detail as { code?: unknown; message?: unknown }
      : null;
    const payloadCode = payload.code ?? detail?.code;
    let payloadMessage: unknown = payload.message ?? detail?.message ?? payload.detail;
    if (Array.isArray(payload.detail)) {
      const validationMessages = payload.detail.flatMap((item) => {
        if (!item || typeof item !== "object") return [];
        const validation = item as { loc?: unknown; msg?: unknown };
        if (typeof validation.msg !== "string") return [];
        const location = Array.isArray(validation.loc)
          ? validation.loc.filter((part) => part !== "body" && part !== "query" && part !== "path")
            .map((part) => String(part)).join(".")
          : "";
        return [location ? `${location}: ${validation.msg}` : validation.msg];
      });
      payloadMessage = validationMessages.length ? validationMessages.join("; ") : "Dữ liệu gửi lên không hợp lệ.";
    }
    if (typeof payloadCode === "string") code = payloadCode;
    if (typeof payloadMessage === "string") message = payloadMessage;
  } catch {
    // Plain text error bodies remain readable for older endpoints.
  }
  const method = (request?.method ?? "GET").toUpperCase();
  const normalizedPath = request?.path.replace(/^\/api(?=\/)/, "").split("?", 1)[0];
  const authAction = method === "POST" && (normalizedPath === "/auth/login" || normalizedPath === "/auth/logout");
  if (status === 401 && authAction && normalizedPath === "/auth/login") {
    message = "Sai thông tin đăng nhập hoặc tài khoản chưa được cấp quyền.";
    code = code ?? "auth_credentials_rejected";
  }
  if (status === 401 && !authAction && typeof window !== "undefined") {
    clearAuthSession();
    try { clearSavedFieldQueue(); } catch { /* localStorage can be blocked */ }
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  }
  if (status === 403 && !authAction && normalizedPath !== "/auth/me" && method !== "GET" && method !== "HEAD"
      && typeof window !== "undefined") {
    window.dispatchEvent(new Event(PERMISSIONS_STALE_EVENT));
  }
  return new ApiError(status, message, code, Boolean(authAction));
}

export function apiErrorMessage(error: unknown, fallback: string): string {
  if (!(error instanceof ApiError)) return error instanceof Error ? error.message : fallback;
  if (error.sessionExpiryExempt) return error.message || fallback;
  if (error.status === 401) return "Phiên đăng nhập đã hết hạn hoặc không hợp lệ. Vui lòng đăng nhập lại.";
  if (error.status === 403) return `Bạn không có quyền thực hiện thao tác này. ${error.message}`;
  if (error.status === 409) return error.message || "Dữ liệu đã thay đổi hoặc vi phạm quy tắc nghiệp vụ. Hãy tải lại trước khi thử lại.";
  if (error.status === 503) return `Dịch vụ hiện chưa sẵn sàng. ${error.message}`;
  return error.message || fallback;
}

// Gọi /api (Vite proxy tới localhost:8000). Identity chỉ lấy từ token phiên máy chủ.
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const session = readAuthSession();
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body !== undefined) headers.set("Content-Type", "application/json");
  if (session?.token) headers.set("Authorization", `Bearer ${session.token}`);
  else headers.delete("Authorization");
  if (session?.site_id) headers.set("X-Site-Id", session.site_id);
  else headers.delete("X-Site-Id");
  headers.delete("X-Role");
  headers.delete("X-User-Id");

  const res = await fetch(`/api${path}`, { ...init, headers });
  if (!res.ok) throw apiErrorFromResponse(res.status, await res.text(), { path, method: init.method });
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}
