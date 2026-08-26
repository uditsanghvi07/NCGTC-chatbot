/**
 * Resolve API base URL for chat widget.
 *
 * Empty → same origin (Vite proxies /chat to FastAPI). Required for VS Code /
 * Dev Tunnel port forwarding: visitors only open the widget URL; the API must
 * not be "http://localhost:8000" on their machine.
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

  // Browser: if the page is opened via port-forward / tunnel, always use
  // same-origin so /chat/documents/upload goes through Vite → local API.
  if (typeof window !== "undefined") {
    const pageHost = window.location.hostname;
    if (!isLoopbackHost(pageHost)) {
      // Remote visitor — never call the developer's localhost.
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
