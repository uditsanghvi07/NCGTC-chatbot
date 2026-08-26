import { apiUrl } from "./baseUrl";

const TOKEN_KEY = "ncgtc_admin_token";

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (!token) sessionStorage.removeItem(TOKEN_KEY);
  else sessionStorage.setItem(TOKEN_KEY, token);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers || {});
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(apiUrl(path), { ...init, headers });
  if (res.status === 401) {
    setToken(null);
    throw new Error("Unauthorized");
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = data.detail || JSON.stringify(data);
    } catch {
      /* ignore */
    }
    throw new Error(typeof detail === "string" ? detail : "Request failed");
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export type SessionRow = {
  session_id: string;
  user_id: string;
  display_name?: string | null;
  ip_address: string;
  location: string;
  message_count: number;
  started_at: string;
  last_active_at: string;
};

export type MessageRow = {
  id: number;
  session_id: string;
  role: string;
  content: string;
  created_at: string;
};

export type DocumentRow = {
  doc_id: string;
  filename: string;
  file_type: string;
  size_bytes: number;
  status: string;
  error_message?: string | null;
  uploaded_by?: string | null;
  uploaded_at: string;
};

export async function login(username: string, password: string): Promise<string> {
  const data = await request<{ access_token: string }>("/admin/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
  setToken(data.access_token);
  return data.access_token;
}

export function listSessions() {
  return request<{ sessions: SessionRow[] }>("/admin/sessions");
}

export function getSession(sessionId: string) {
  return request<{
    session: {
      session_id: string;
      user_id: string;
      display_name?: string | null;
      ip_address: string;
      location: string;
      user_agent: string;
      started_at: string;
    };
    messages: MessageRow[];
  }>(`/admin/sessions/${encodeURIComponent(sessionId)}`);
}

export function listDocuments() {
  return request<{ documents: DocumentRow[] }>("/admin/documents");
}

export async function uploadDocument(file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<{ doc_id: string; status: string }>("/admin/documents/upload", {
    method: "POST",
    body,
  });
}

export function deleteDocument(docId: string) {
  return request<{ doc_id: string; purged: boolean; filename?: string; disk_removed?: boolean }>(
    `/admin/documents/${encodeURIComponent(docId)}`,
    { method: "DELETE" },
  );
}

export function previewDocument(docId: string) {
  return request<{
    doc_id: string;
    filename: string;
    preview: string;
    truncated: boolean;
    preview_chars: number;
  }>(`/admin/documents/${encodeURIComponent(docId)}/preview`);
}

const INLINE_OPEN = new Set(["pdf", "txt"]);

/** Fetch the original file with admin auth and open it (PDF in a new tab; CSV/Excel/Word download). */
export async function openDocumentFile(doc: Pick<DocumentRow, "doc_id" | "filename" | "file_type">): Promise<void> {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const res = await fetch(apiUrl(`/admin/documents/${encodeURIComponent(doc.doc_id)}/file`), {
    headers,
  });
  if (res.status === 401) {
    setToken(null);
    throw new Error("Unauthorized");
  }
  if (!res.ok) {
    throw new Error("Could not open the document file");
  }

  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const ext = (doc.file_type || "").toLowerCase();
  try {
    if (INLINE_OPEN.has(ext)) {
      const tab = window.open(url, "_blank", "noopener,noreferrer");
      if (!tab) {
        const a = document.createElement("a");
        a.href = url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.click();
      }
    } else {
      const a = document.createElement("a");
      a.href = url;
      a.download = doc.filename || "document";
      a.rel = "noopener noreferrer";
      document.body.appendChild(a);
      a.click();
      a.remove();
    }
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  }
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatWhen(iso: string): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString();
}
