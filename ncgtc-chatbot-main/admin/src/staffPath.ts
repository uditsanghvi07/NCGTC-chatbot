/** Prefix admin UI routes with /staff when hosted inside the widget (same port). */
export function staffPrefix(): string {
  if (typeof window === "undefined") return "";
  const path = window.location.pathname;
  if (path === "/staff" || path.startsWith("/staff/")) return "/staff";
  return "";
}

export function staffTo(path: string): string {
  const p = path.startsWith("/") ? path : `/${path}`;
  return `${staffPrefix()}${p}`;
}
