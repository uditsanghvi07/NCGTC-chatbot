/**
 * Local, per-browser chat session list for the sidebar (ChatGPT/Claude-style).
 *
 * NOTE: this is a *view* list only. Removing an entry here only hides it from
 * this device's sidebar — it does not delete the server-side record. Chat
 * history is intentionally never deleted server-side (audit/compliance), see
 * backend/db.py.
 */

export type SessionMeta = {
  id: string;
  title: string;
  updatedAt: string;
};

const LIST_KEY = "ncgtc_sessions_v1";
const NAME_KEY = "ncgtc_display_name";

export function loadSessions(): SessionMeta[] {
  try {
    const raw = localStorage.getItem(LIST_KEY);
    const parsed = raw ? (JSON.parse(raw) as SessionMeta[]) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function saveSessions(list: SessionMeta[]): void {
  localStorage.setItem(LIST_KEY, JSON.stringify(list));
}

export function chatTitleFromName(name: string): string {
  const n = name.trim();
  return n || "New chat";
}

export function upsertSession(id: string, title: string, placeholderName = ""): SessionMeta[] {
  const list = loadSessions();
  const idx = list.findIndex((s) => s.id === id);
  const nowIso = new Date().toISOString();
  const trimmedTitle = title.slice(0, 80);
  const name = placeholderName.trim();

  if (idx >= 0) {
    const prev = list[idx];
    const isPlaceholder =
      !prev.title || prev.title === "New chat" || (name !== "" && prev.title === name);
    const nextTitle = isPlaceholder ? trimmedTitle : prev.title;
    const updated: SessionMeta = { ...prev, title: nextTitle, updatedAt: nowIso };
    list.splice(idx, 1);
    list.unshift(updated);
  } else {
    list.unshift({ id, title: trimmedTitle, updatedAt: nowIso });
  }
  saveSessions(list);
  return list;
}

export function setSessionTitle(id: string, title: string): SessionMeta[] {
  const list = loadSessions();
  const trimmed = (title.trim() || "New chat").slice(0, 80);
  const nowIso = new Date().toISOString();
  const idx = list.findIndex((s) => s.id === id);
  const record: SessionMeta =
    idx >= 0
      ? { ...list[idx], title: trimmed, updatedAt: nowIso }
      : { id, title: trimmed, updatedAt: nowIso };
  if (idx >= 0) list.splice(idx, 1);
  list.unshift(record);
  saveSessions(list);
  return list;
}

export function clearAllSessions(): SessionMeta[] {
  saveSessions([]);
  return [];
}

export function removeSession(id: string): SessionMeta[] {
  const list = loadSessions().filter((s) => s.id !== id);
  saveSessions(list);
  return list;
}

export function getDisplayName(): string {
  return localStorage.getItem(NAME_KEY) || "";
}

export function setDisplayName(name: string): void {
  const n = name.trim();
  if (!n) {
    localStorage.removeItem(NAME_KEY);
    return;
  }
  localStorage.setItem(NAME_KEY, n);
}

export function clearDisplayName(): void {
  localStorage.removeItem(NAME_KEY);
}

export function newSessionId(): string {
  return crypto.randomUUID();
}
