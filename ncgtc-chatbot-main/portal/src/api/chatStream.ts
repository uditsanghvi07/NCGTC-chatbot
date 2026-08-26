import { apiUrl } from "./baseUrl";

export type StreamSource = {
  title: string;
  url?: string;
  doc_id?: string;
  filename?: string;
};

export function documentFileUrl(docId: string, sessionId?: string): string {
  const qs = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : "";
  return apiUrl(`/chat/documents/${encodeURIComponent(docId)}/file${qs}`);
}

export function resolveSourceOpenUrl(
  source: StreamSource | undefined,
  sessionId?: string,
): string | undefined {
  if (!source) return undefined;
  const web = canonicalizePublicUrl((source.url || "").trim());
  if (web) {
    if (web.startsWith("/")) return apiUrl(web);
    return web;
  }
  const docId = (source.doc_id || "").trim();
  if (docId) return documentFileUrl(docId, sessionId);
  return undefined;
}

export function canonicalizePublicUrl(url: string): string {
  const raw = (url || "").trim();
  if (!raw) return "";
  return raw
    .replace(/:\/\/(?:www\.)?ncgtc\.in\/+/gi, "://www.ncgtc.in/")
    .replace(/([^:]\/)\/+/g, "$1");
}

export type StreamHandlers = {
  onMeta?: (meta: {
    intent?: string;
    chunk_count?: number;
    sources?: StreamSource[];
  }) => void;
  onToken: (token: string) => void;
  onDone: (full: string, sources?: StreamSource[]) => void;
  onError: (message: string) => void;
};

export async function streamChat(
  sessionId: string,
  message: string,
  displayName: string | undefined,
  handlers: StreamHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(apiUrl("/chat/stream"), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
    body: JSON.stringify({
      session_id: sessionId,
      message,
      display_name: displayName || undefined,
    }),
    signal,
  });

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* ignore */
    }
    handlers.onError(detail || `Request failed (${res.status})`);
    return;
  }

  if (!res.body) {
    handlers.onError("No response stream from server.");
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const parts = buffer.split("\n\n");
    buffer = parts.pop() || "";

    for (const part of parts) {
      const lines = part.split("\n");
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed.startsWith("data:")) continue;
        const raw = trimmed.slice(5).trim();
        if (!raw || raw === "[DONE]") continue;
        let payload: Record<string, unknown>;
        try {
          payload = JSON.parse(raw) as Record<string, unknown>;
        } catch {
          continue;
        }
        const type = String(payload.type || "");
        if (type === "meta") {
          handlers.onMeta?.({
            intent: payload.intent as string | undefined,
            chunk_count: payload.chunk_count as number | undefined,
            sources: payload.sources as StreamSource[] | undefined,
          });
        } else if (type === "token") {
          handlers.onToken(String(payload.content || ""));
        } else if (type === "done") {
          handlers.onDone(
            String(payload.content || ""),
            payload.sources as StreamSource[] | undefined,
          );
        } else if (type === "error") {
          handlers.onError(String(payload.message || "Streaming error"));
        }
      }
    }
  }
}

export async function saveSessionProfile(
  sessionId: string,
  displayName: string,
): Promise<void> {
  const res = await fetch(apiUrl("/chat/profile"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      display_name: displayName || undefined,
    }),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* ignore */
    }
    throw new Error(detail || `Failed to save name (${res.status})`);
  }
}

export type UploadResult = { doc_id: string; filename: string; status: string };

export async function uploadChatDocument(
  file: File,
  sessionId: string,
  displayName?: string,
): Promise<UploadResult> {
  const form = new FormData();
  form.append("file", file);
  form.append("session_id", sessionId);
  if (displayName) form.append("display_name", displayName);

  const url = apiUrl("/chat/documents/upload");
  const res = await fetch(url, {
    method: "POST",
    body: form,
    headers: { "X-Session-Id": sessionId },
  });

  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* ignore */
    }
    throw new Error(detail || `Upload failed (${res.status})`);
  }
  return res.json();
}

export type DocumentStatus = {
  doc_id: string;
  filename: string;
  status: "queued" | "processing" | "embedded" | "failed" | string;
  error_message?: string | null;
};

export async function fetchDocumentStatus(docId: string): Promise<DocumentStatus> {
  const res = await fetch(apiUrl(`/chat/documents/${encodeURIComponent(docId)}/status`));
  if (!res.ok) throw new Error(`Status check failed (${res.status})`);
  return res.json();
}
