export class ApiError extends Error {
  constructor(public status: number, message: string, public code: string | null = null) {
    super(message);
  }
}

// Goi /api (Vite proxy toi localhost:8000 khi chay dev).
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { "Content-Type": "application/json" }, ...init });
  if (!res.ok) {
    const raw = await res.text();
    let message = raw || `HTTP ${res.status}`;
    let code: string | null = null;
    try {
      const payload = JSON.parse(raw) as { code?: unknown; message?: unknown; detail?: unknown };
      const detail = payload.detail && typeof payload.detail === "object"
        ? payload.detail as { code?: unknown; message?: unknown }
        : null;
      const payloadCode = payload.code ?? detail?.code;
      const payloadMessage = payload.message ?? detail?.message ?? payload.detail;
      if (typeof payloadCode === "string") code = payloadCode;
      if (typeof payloadMessage === "string") message = payloadMessage;
    } catch {
      // Plain text error bodies remain readable for older endpoints.
    }
    throw new ApiError(res.status, message, code);
  }
  return (await res.json()) as T;
}
