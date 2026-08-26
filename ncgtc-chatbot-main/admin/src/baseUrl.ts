/**
 * Resolve API base URL for admin app.
 * Empty → same origin (Vite proxies to FastAPI) — required for port forwarding.
 */
function isLoopbackHost(hostname: string): boolean {
  const h = hostname.toLowerCase();
  return h === "localhost" || h === "127.0.0.1" || h === "[::1]" || h === "::1";
}

function looksLikeLoopbackUrl(url: string): boolean {
  try {
    const u = new URL(url.includes("://") ? url : `http://${url}`);
    return isLoopbackHost(u.hostname);
  } catch {
    return /localhost|127\.0\.0\.1/i.test(url);
  }
}

function resolveApiBase(): string {
  const raw = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";
  const trimmed = raw.trim().replace(/\/$/, "");

  if (typeof window !== "undefined") {
    const pageHost = window.location.hostname;
    if (!isLoopbackHost(pageHost)) {
      if (!trimmed || looksLikeLoopbackUrl(trimmed)) {
        return "";
      }
    }
  }

  if (!trimmed || trimmed === "/") return "";
  return trimmed;
}

export const API_BASE = resolveApiBase();

export function apiUrl(path: string): string {
  const p = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE}${p}`;
}
