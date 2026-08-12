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

export function upsertSession(id: string, title: string): SessionMeta[] {
  const list = loadSessions();
  const idx = list.findIndex((s) => s.id === id);
  const nowIso = new Date().toISOString();
  if (idx >= 0) {
    list[idx] = { ...list[idx], updatedAt: nowIso };
  } else {
    list.unshift({ id, title: title.slice(0, 80), updatedAt: nowIso });
  }
  saveSessions(list);
  return list;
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
  localStorage.setItem(NAME_KEY, name.trim());
}

export function newSessionId(): string {
  return crypto.randomUUID();
}
