import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchDocumentStatus,
  fetchSessionMessages,
  resolveSourceOpenUrl,
  saveSessionProfile,
  streamChat,
  uploadChatDocument,
  StreamSource,
} from "../api/chatStream";
import {
  clearAllSessions,
  getDisplayName,
  loadSessions,
  newSessionId,
  removeSession,
  setDisplayName as persistDisplayName,
  upsertSession,
  SessionMeta,
} from "../lib/sessions";
import { ChatHeader } from "./ChatHeader";
import { ChatInput } from "./ChatInput";
import { MessageList, UiMessage } from "./MessageList";
import { Sidebar } from "./Sidebar";
import { logoUrl } from "./BrandLogo";

function shortId(): string {
  return crypto.randomUUID();
}

function titleFromMessage(text: string): string {
  const clean = text.trim().replace(/\s+/g, " ");
  return clean.length > 60 ? `${clean.slice(0, 57)}...` : clean;
}

const POLL_INTERVAL_MS = 2500;
const POLL_TIMEOUT_MS = 60_000;

export function ChatApp() {
  const [sessions, setSessions] = useState<SessionMeta[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<UiMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [loadingThread, setLoadingThread] = useState(false);
  const [displayName, setDisplayNameState] = useState("");
  const [composeReady, setComposeReady] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const lastUserText = useRef<string>("");
  const abortRef = useRef<AbortController | null>(null);
  const nameDraftRef = useRef<string>("");
  const currentSessionIdRef = useRef<string | null>(null);

  currentSessionIdRef.current = currentSessionId;

  useEffect(() => {
    setSessions(loadSessions());
    const stored = getDisplayName();
    setDisplayNameState(stored);
    nameDraftRef.current = stored;
  }, []);

  const startNewChat = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);

    const sessionId = newSessionId();
    setCurrentSessionId(sessionId);
    setMessages([]);
    setSessions(upsertSession(sessionId, "New chat"));
    setComposeReady(false);
    setMobileOpen(false);
  }, []);

  const selectSession = useCallback(async (id: string) => {
    setCurrentSessionId(id);
    setComposeReady(false);
    setLoadingThread(true);
    try {
      const history = await fetchSessionMessages(id);
      setMessages(
        history
          .filter((m) => m.role === "user" || m.role === "assistant")
          .map((m) => ({
            id: String(m.id),
            role: m.role as "user" | "assistant",
            content: m.content,
          })),
      );
    } finally {
      setLoadingThread(false);
    }
  }, []);

  const onNameDraft = useCallback((name: string) => {
    nameDraftRef.current = name;
  }, []);

  const onNameChange = useCallback(async (name: string) => {
    const cleaned = name.trim();
    persistDisplayName(cleaned);
    setDisplayNameState(cleaned);
    nameDraftRef.current = cleaned;

    const sessionId = currentSessionIdRef.current;
    if (!sessionId) return;

    try {
      await saveSessionProfile(sessionId, cleaned);
    } catch (err) {
      console.error("Failed to save display name to server", err);
      window.alert(
        err instanceof Error ? err.message : "Could not save your name. Please try again.",
      );
    }
  }, []);

  const deleteSession = useCallback((id: string) => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
    const remaining = removeSession(id);
    setSessions(remaining);
    if (id === currentSessionIdRef.current) {
      setCurrentSessionId(null);
      setMessages([]);
    }
  }, []);

  const clearChatHistory = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
    setSessions(clearAllSessions());
    setCurrentSessionId(null);
    setMessages([]);
  }, []);

  const sendMessage = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || abortRef.current) return;

      let sessionId = currentSessionId;
      if (!sessionId) {
        sessionId = newSessionId();
        setCurrentSessionId(sessionId);
      }
      setSessions(upsertSession(sessionId, titleFromMessage(trimmed), nameDraftRef.current));

      lastUserText.current = trimmed;
      const userId = shortId();
      const assistantId = shortId();

      setMessages((prev) => [
        ...prev,
        { id: userId, role: "user", content: trimmed },
        { id: assistantId, role: "assistant", content: "", streaming: true },
      ]);
      setStreaming(true);

      const controller = new AbortController();
      abortRef.current = controller;
      let sources: StreamSource[] = [];

      try {
        await streamChat(
          sessionId,
          trimmed,
          displayName || undefined,
          {
            onMeta: (meta) => {
              if (meta.sources?.length) sources = meta.sources;
            },
            onToken: (token) => {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId ? { ...m, content: m.content + token, streaming: true } : m,
                ),
              );
            },
            onDone: (full, doneSources) => {
              if (doneSources?.length) sources = doneSources;
              const listed = sources
                .map((s) => ({
                  title: s.title,
                  url: resolveSourceOpenUrl(s, sessionId),
                }))
                .filter((s) => s.url)
                .slice(0, 2);
              const primary = listed[0];
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        content: full,
                        streaming: false,
                        error: undefined,
                        sourceTitle: primary?.title,
                        sourceUrl: primary?.url,
                        sources: listed,
                      }
                    : m,
                ),
              );
              setStreaming(false);
              abortRef.current = null;
            },
            onError: (message) => {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId
                    ? {
                        ...m,
                        streaming: false,
                        error: message || "Something went wrong while responding.",
                      }
                    : m,
                ),
              );
              setStreaming(false);
              abortRef.current = null;
            },
          },
          controller.signal,
        );
      } catch (err) {
        if ((err as Error).name === "AbortError") return;
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? {
                  ...m,
                  streaming: false,
                  error: err instanceof Error ? err.message : "Network error",
                }
              : m,
          ),
        );
        setStreaming(false);
        abortRef.current = null;
      }
    },
    [currentSessionId, displayName],
  );

  const attachDocument = useCallback(
    async (file: File) => {
      let sessionId = currentSessionId;
      if (!sessionId) {
        sessionId = newSessionId();
        setCurrentSessionId(sessionId);
      }
      setSessions(
        upsertSession(
          sessionId,
          titleFromMessage(`Document: ${file.name}`),
          nameDraftRef.current,
        ),
      );

      const noteId = shortId();
      setMessages((prev) => [
        ...prev,
        {
          id: noteId,
          role: "assistant",
          content: `Attached: ${file.name} — uploading…`,
        },
      ]);

      try {
        const result = await uploadChatDocument(file, sessionId, displayName || undefined);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === noteId
              ? { ...m, content: `Attached: ${result.filename} — processing…` }
              : m,
          ),
        );

        const startedAt = Date.now();
        const poll = async () => {
          if (Date.now() - startedAt > POLL_TIMEOUT_MS) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === noteId
                  ? { ...m, content: `Attached: ${result.filename} — still processing. Ask about it shortly.` }
                  : m,
              ),
            );
            return;
          }
          try {
            const status = await fetchDocumentStatus(result.doc_id);
            if (status.status === "embedded") {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === noteId
                    ? { ...m, content: `Attached: ${status.filename} — ready. Ask a question about it.` }
                    : m,
                ),
              );
              return;
            }
            if (status.status === "failed") {
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === noteId
                    ? {
                        ...m,
                        content: `Attached: ${status.filename} — processing failed.`,
                        error: status.error_message || "The document could not be processed.",
                      }
                    : m,
                ),
              );
              return;
            }
            setTimeout(poll, POLL_INTERVAL_MS);
          } catch {
            setTimeout(poll, POLL_INTERVAL_MS);
          }
        };
        setTimeout(poll, POLL_INTERVAL_MS);
      } catch (err) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === noteId
              ? {
                  ...m,
                  content: `Attached: ${file.name} — upload failed.`,
                  error: err instanceof Error ? err.message : "Upload failed",
                }
              : m,
          ),
        );
      }
    },
    [currentSessionId, displayName],
  );

  const onRetry = useCallback(
    (messageId: string) => {
      const text = lastUserText.current;
      if (!text) return;
      setMessages((prev) => {
        const idx = prev.findIndex((m) => m.id === messageId);
        if (idx < 0) return prev;
        return prev.slice(0, Math.max(0, idx - 1));
      });
      void sendMessage(text);
    },
    [sendMessage],
  );

  return (
    <div className="app-shell h-[100dvh] w-full overflow-hidden font-sans text-text">
      <div className="app-shell__glow" aria-hidden>
        <img src={logoUrl} alt="" className="app-shell__logo-blur" draggable={false} />
      </div>
      <div className="app-shell__veil" aria-hidden />
      <div className="app-shell__content">
        <Sidebar
          sessions={sessions}
          currentSessionId={currentSessionId}
          displayName={displayName}
          onNewChat={startNewChat}
          onSelect={(id) => void selectSession(id)}
          onDelete={deleteSession}
          onClearHistory={clearChatHistory}
          onNameChange={onNameChange}
          onNameDraft={onNameDraft}
          mobileOpen={mobileOpen}
          onCloseMobile={() => setMobileOpen(false)}
        />
        <div className="flex min-w-0 flex-1 flex-col">
          <ChatHeader onOpenMenu={() => setMobileOpen(true)} />
          {loadingThread ? (
            <div className="flex min-h-0 flex-1 items-center justify-center text-sm text-text-muted">
              Loading chat…
            </div>
          ) : (
            <MessageList
              messages={messages}
              sessionId={currentSessionId}
              onStarter={(p) => void sendMessage(p)}
              onCompose={() => setComposeReady(true)}
              composeReady={composeReady}
              onRetry={onRetry}
              startersDisabled={streaming}
            />
          )}
          <ChatInput
            disabled={streaming}
            highlight={composeReady && messages.length === 0}
            onSend={(t) => void sendMessage(t)}
            onAttach={(f) => void attachDocument(f)}
          />
        </div>
      </div>
    </div>
  );
}
