const NAME_KEY = "ncgtc_portal_display_name";
const SESSION_KEY = "ncgtc_portal_session_id";
const GREETING_DISMISSED_KEY = "ncgtc_portal_greeting_dismissed";

export function getDisplayName(): string {
  return localStorage.getItem(NAME_KEY) || "";
}

export function setDisplayName(name: string): void {
  localStorage.setItem(NAME_KEY, name.trim());
}

export function getOrCreateSessionId(): string {
  const existing = sessionStorage.getItem(SESSION_KEY);
  if (existing) return existing;
  const id = crypto.randomUUID();
  sessionStorage.setItem(SESSION_KEY, id);
  return id;
}

export function rotateSessionId(): string {
  const id = crypto.randomUUID();
  sessionStorage.setItem(SESSION_KEY, id);
  return id;
}

export function isGreetingDismissed(): boolean {
  return sessionStorage.getItem(GREETING_DISMISSED_KEY) === "1";
}

export function dismissGreeting(): void {
  sessionStorage.setItem(GREETING_DISMISSED_KEY, "1");
}
