export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// Goi /api (Vite proxy toi localhost:8000 khi chay dev).
export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, { headers: { "Content-Type": "application/json" }, ...init });
  if (!res.ok) throw new ApiError(res.status, await res.text());
  return (await res.json()) as T;
}
