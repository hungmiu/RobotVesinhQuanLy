export interface AuthSession {
  token: string;
  expires_at: string;
  site_ids: string[];
  site_id: string | null;
}

const STORAGE_KEY = "vclean.auth-session";

function storage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

export function readAuthSession(): AuthSession | null {
  const target = storage();
  if (!target) return null;
  try {
    const raw = target.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<AuthSession>;
    if (typeof parsed.token !== "string" || !parsed.token
        || typeof parsed.expires_at !== "string" || !Array.isArray(parsed.site_ids)
        || !parsed.site_ids.every((siteId) => typeof siteId === "string")) {
      target.removeItem(STORAGE_KEY);
      return null;
    }
    const expiresAt = Date.parse(parsed.expires_at);
    if (!Number.isFinite(expiresAt) || expiresAt <= Date.now()) {
      target.removeItem(STORAGE_KEY);
      return null;
    }
    const siteIds = parsed.site_ids as string[];
    const selected = typeof parsed.site_id === "string" && siteIds.includes(parsed.site_id)
      ? parsed.site_id
      : siteIds.length === 1 ? siteIds[0] : null;
    return { token: parsed.token, expires_at: parsed.expires_at, site_ids: siteIds, site_id: selected };
  } catch {
    try { target.removeItem(STORAGE_KEY); } catch { /* storage can be blocked */ }
    return null;
  }
}

export function saveAuthSession(session: AuthSession): void {
  const target = storage();
  if (!target) throw new Error("Trình duyệt không cho phép lưu phiên trong sessionStorage.");
  try {
    target.setItem(STORAGE_KEY, JSON.stringify(session));
  } catch {
    throw new Error("Không thể lưu phiên đăng nhập trong sessionStorage.");
  }
}

export function clearAuthSession(): void {
  const target = storage();
  if (!target) return;
  try { target.removeItem(STORAGE_KEY); } catch { /* storage can be blocked */ }
}
