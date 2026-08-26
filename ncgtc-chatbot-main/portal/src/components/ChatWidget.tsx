import { useEffect, useLayoutEffect, useRef, useState } from "react";
import logoUrl from "../assets/ncgtc-logo.png";
import logoMarkUrl from "../assets/ncgtc-logo-mark.png";
import {
  fetchDocumentStatus,
  resolveSourceOpenUrl,
  saveSessionProfile,
  streamChat,
  uploadChatDocument,
  type StreamSource,
} from "../api/chatStream";
import { copy, type Lang } from "../lib/copy";
import {
  dismissGreeting,
  getOrCreateSessionId,
  isGreetingDismissed,
  rotateSessionId,
  setDisplayName as persistName,
} from "../lib/portalSession";
import { renderTextWithLinks } from "../lib/richText";
import { QuickButtons } from "./QuickButtons";

type Msg = {
  id: string;
  role: "user" | "assistant";
  content: string;
  streaming?: boolean;
  error?: string;
  sourceTitle?: string;
  sourceUrl?: string;
  sources?: { title: string; url?: string }[];
};

type BrowserSpeech = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start: () => void;
  stop: () => void;
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
};

const POLL_MS = 2500;
const POLL_TIMEOUT = 60_000;
const ACCEPT = ".pdf,.csv,.ppt,.pptx,.docx,.txt";
const COMPOSER_MAX_PX = 168;

function autosizeTextarea(el: HTMLTextAreaElement | null, maxPx = COMPOSER_MAX_PX) {
  if (!el) return;
  el.style.height = "auto";
  const next = Math.min(el.scrollHeight, maxPx);
  el.style.height = `${next}px`;
  el.style.overflowY = el.scrollHeight > maxPx ? "auto" : "hidden";
}

export function ChatWidget() {
  const [open, setOpen] = useState(false);
  const [showGreeting, setShowGreeting] = useState(!isGreetingDismissed());
  const [lang, setLang] = useState<Lang>("en");
  const [langOpen, setLangOpen] = useState(false);
  const [sessionId, setSessionId] = useState(() => getOrCreateSessionId());
  const [displayName, setDisplayName] = useState("");
  const [awaitingName, setAwaitingName] = useState(true);
  const [messages, setMessages] = useState<Msg[]>(() => [
    {
      id: crypto.randomUUID(),
      role: "assistant",
      content: copy.en.askName,
    },
  ]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [listening, setListening] = useState(false);
  const [notice, setNotice] = useState("");
  const [showQuick, setShowQuick] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const recRef = useRef<{ stop: () => void } | null>(null);
  const scrollerRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const t = copy[lang];

  useLayoutEffect(() => {
    autosizeTextarea(composerRef.current);
  }, [input, open]);

  useEffect(() => {
    scrollerRef.current?.scrollTo({ top: scrollerRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, open]);

  useEffect(() => {
    if (open && !streaming) composerRef.current?.focus();
  }, [open, streaming]);

  useEffect(() => {
    if (!open || streaming) return;
    function onWindowKeyDown(e: KeyboardEvent) {
      const box = composerRef.current;
      if (!box) return;
      const target = e.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          target.isContentEditable
        ) {
          return;
        }
      }
      if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
      if (e.key === "Tab" || e.key === "Escape" || e.key === "Shift") return;
      if (/^F\d{1,2}$/.test(e.key)) return;

      box.focus();
      if (e.key.length === 1) {
        e.preventDefault();
        setInput((v) => v + e.key);
      } else if (e.key === "Backspace") {
        e.preventDefault();
        setInput((v) => v.slice(0, -1));
      }
    }
    window.addEventListener("keydown", onWindowKeyDown);
    return () => window.removeEventListener("keydown", onWindowKeyDown);
  }, [open, streaming]);

  useEffect(() => {
    if (!notice || listening) return;
    const id = window.setTimeout(() => setNotice(""), 3500);
    return () => window.clearTimeout(id);
  }, [notice, listening]);

  function stopMic() {
    const rec = recRef.current;
    recRef.current = null;
    setListening(false);
    try {
      rec?.stop();
    } catch {
      /* already stopped */
    }
  }

  function closeGreeting() {
    dismissGreeting();
    setShowGreeting(false);
  }

  function openChat() {
    closeGreeting();
    setOpen(true);
  }

  function applyLang(next: Lang) {
    setLang(next);
    setLangOpen(false);
    setMessages((prev) => {
      if (prev.length === 1 && prev[0].role === "assistant") {
        const named = displayName;
        return [
          {
            ...prev[0],
            content: named ? copy[next].namedHello(named) : copy[next].askName,
          },
        ];
      }
      return prev;
    });
  }

  async function collectName(raw: string) {
    const name = raw.trim();
    if (!name) return;
    persistName(name);
    setDisplayName(name);
    setAwaitingName(false);
    setShowQuick(true);
    setInput("");
    setMessages((prev) => [
      ...prev,
      { id: crypto.randomUUID(), role: "user", content: name },
      { id: crypto.randomUUID(), role: "assistant", content: t.namedHello(name) },
    ]);
    try {
      await saveSessionProfile(sessionId, name);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not save name.");
    }
  }

  async function sendQuestion(text: string) {
    const trimmed = text.trim();
    if (!trimmed || streaming) return;
    if (awaitingName) {
      await collectName(trimmed);
      return;
    }

    const userId = crypto.randomUUID();
    const assistantId = crypto.randomUUID();
    setMessages((prev) => [
      ...prev,
      { id: userId, role: "user", content: trimmed },
      { id: assistantId, role: "assistant", content: "", streaming: true },
    ]);
    setInput("");
    setStreaming(true);
    setShowQuick(false);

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
                      sourceTitle: primary?.title,
                      sourceUrl: primary?.url,
                      sources: listed,
                    }
                  : m,
              ),
            );
            setStreaming(false);
            abortRef.current = null;
            setShowQuick(false);
          },
          onError: (message) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, streaming: false, error: message } : m,
              ),
            );
            setStreaming(false);
            abortRef.current = null;
            setShowQuick(false);
          },
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as Error).name === "AbortError") return;
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? { ...m, streaming: false, error: err instanceof Error ? err.message : "Network error" }
            : m,
        ),
      );
      setStreaming(false);
      abortRef.current = null;
      setShowQuick(false);
    }
  }

  async function onRefresh() {
    abortRef.current?.abort();
    abortRef.current = null;
    stopMic();
    setStreaming(false);
    const nextId = rotateSessionId();
    setSessionId(nextId);
    const named = displayName;
    setAwaitingName(!named);
    setShowQuick(Boolean(named));
    setMessages([
      {
        id: crypto.randomUUID(),
        role: "assistant",
        content: named ? t.namedHello(named) : t.askName,
      },
    ]);
    if (named) {
      try {
        await saveSessionProfile(nextId, named);
      } catch {
        /* admin still sees later messages */
      }
    }
  }

  function toggleMic() {
    const w = window as Window & {
      SpeechRecognition?: new () => BrowserSpeech;
      webkitSpeechRecognition?: new () => BrowserSpeech;
    };
    const Ctor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Ctor) {
      setNotice(t.micUnsupported);
      return;
    }
    if (listening) {
      stopMic();
      return;
    }
    const rec = new Ctor();
    rec.lang = lang === "hi" ? "hi-IN" : "en-IN";
    rec.interimResults = false;
    rec.continuous = false;
    rec.onresult = (ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => {
      const said = ev.results[0]?.[0]?.transcript || "";
      if (said) setInput((prev) => (prev ? `${prev} ${said}` : said));
    };
    rec.onerror = () => stopMic();
    rec.onend = () => stopMic();
    recRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      stopMic();
      setNotice(t.micUnsupported);
    }
  }

  async function attachFile(file: File) {
    if (awaitingName) {
      setNotice(lang === "hi" ? "पहले अपना नाम लिखें।" : "Please share your name first.");
      return;
    }
    const noteId = crypto.randomUUID();
    setMessages((prev) => [
      ...prev,
      { id: noteId, role: "assistant", content: `Attached: ${file.name} — uploading…` },
    ]);
    try {
      const result = await uploadChatDocument(file, sessionId, displayName || undefined);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === noteId ? { ...m, content: `Attached: ${result.filename} — processing…` } : m,
        ),
      );
      const started = Date.now();
      const poll = async () => {
        if (Date.now() - started > POLL_TIMEOUT) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === noteId
                ? { ...m, content: `Attached: ${result.filename} — still processing.` }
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
                m.id === noteId ? { ...m, content: t.uploadReady(status.filename) } : m,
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
                      content: t.uploadFail(status.filename),
                      error: status.error_message || undefined,
                    }
                  : m,
              ),
            );
            return;
          }
          window.setTimeout(poll, POLL_MS);
        } catch {
          window.setTimeout(poll, POLL_MS);
        }
      };
      window.setTimeout(poll, POLL_MS);
    } catch (err) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === noteId
            ? {
                ...m,
                content: t.uploadFail(file.name),
                error: err instanceof Error ? err.message : "Upload failed",
              }
            : m,
        ),
      );
    }
  }

  async function onOtherTopic() {
    if (streaming || awaitingName) return;
    setShowQuick(false);
    setMessages((prev) => [
      ...prev,
      { id: crypto.randomUUID(), role: "user", content: lang === "hi" ? "अन्य" : "Other" },
      { id: crypto.randomUUID(), role: "assistant", content: t.otherAsk },
    ]);
  }

  const showQuickButtons = !awaitingName && showQuick;

  return (
    <div className="fixed bottom-5 right-5 z-50 flex flex-col items-end gap-3">
      {open ? (
        <section className="chat-window" aria-label="NCGTC AI Assistant chat">
          <header className="chat-header flex items-center gap-2 px-3 py-2.5 text-white">
            <button
              type="button"
              aria-label="Start a new conversation"
              title="Refresh"
              onClick={() => void onRefresh()}
              className="icon-btn text-white/90 hover:bg-white/10"
            >
              <RefreshIcon />
            </button>
            <div className="relative">
              <img
                src={logoUrl}
                alt=""
                className="h-10 w-10 rounded-full bg-white object-contain p-0.5"
              />
              <span className="absolute bottom-0 right-0 h-2.5 w-2.5 rounded-full border-2 border-[#004c83] bg-[#22c55e]" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-extrabold">{t.title}</div>
              <div className="text-[11px] text-white/75">{t.online}</div>
            </div>
            <div className="relative">
              <button
                type="button"
                className="rounded-md px-2 py-1 text-[11px] font-semibold hover:bg-white/10"
                onClick={() => setLangOpen((v) => !v)}
              >
                {lang === "hi" ? t.hindi : t.english} ▾
              </button>
              {langOpen ? (
                <div className="absolute right-0 top-8 z-10 min-w-[140px] overflow-hidden rounded-lg bg-white py-1 text-deep shadow-lg">
                  <button
                    type="button"
                    className="block w-full px-3 py-1.5 text-left text-xs hover:bg-slate-100"
                    onClick={() => applyLang("en")}
                  >
                    English (en)
                  </button>
                  <button
                    type="button"
                    className="block w-full px-3 py-1.5 text-left text-xs hover:bg-slate-100"
                    onClick={() => applyLang("hi")}
                  >
                    हिन्दी (hi)
                  </button>
                </div>
              ) : null}
            </div>
            <button
              type="button"
              aria-label="Close chat"
              className="icon-btn hover:bg-white/10"
              onClick={() => {
                stopMic();
                setOpen(false);
              }}
            >
              <CloseIcon />
            </button>
          </header>
          <div className="tricolor" />

          <div className="chat-pane min-h-0 flex-1">
            <div className="chat-smoke" aria-hidden />
            <img className="chat-watermark" src={logoMarkUrl} alt="" aria-hidden />
            <div ref={scrollerRef} className="chat-scroll space-y-3 overflow-y-auto px-3 py-4">
            {messages.map((m) => (
              <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
                {m.role === "assistant" ? (
                  <img src={logoUrl} alt="" className="mr-2 mt-1 h-7 w-7 rounded-full bg-white object-contain p-0.5" />
                ) : null}
                <div className={m.role === "user" ? "user-bubble max-w-[78%] px-3 py-2 text-[13px]" : "bot-bubble max-w-[78%] px-3 py-2 text-[13px] leading-relaxed text-deep"}>
                  {m.streaming && !m.content.trim() ? (
                    <span className="dot-typing">
                      <span />
                      <span />
                      <span />
                    </span>
                  ) : (
                    m.content.split("\n").map((line, i) => (
                      <p key={i} className={i ? "mt-1" : ""}>
                        {renderTextWithLinks(line, m.role === "user")}
                      </p>
                    ))
                  )}
                  {m.error ? <p className="mt-1 text-[12px] text-red-600">{m.error}</p> : null}
                  {(m.sources?.length ? m.sources : m.sourceTitle ? [{ title: m.sourceTitle, url: m.sourceUrl }] : [])
                    .filter((s) => s.url)
                    .slice(0, 2)
                    .map((s) => (
                      <a
                        key={`${s.title}-${s.url}`}
                        href={s.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="mt-2 block max-w-full truncate text-[11px] font-bold text-mid underline"
                      >
                        {s.title}
                      </a>
                    ))}
                </div>
              </div>
            ))}

            {showQuickButtons ? (
              <QuickButtons
                lang={lang}
                disabled={streaming}
                onPick={(prompt) => void sendQuestion(prompt)}
                onOther={() => onOtherTopic()}
              />
            ) : null}
            </div>
          </div>

          {listening ? (
            <p className="px-4 pb-1 text-center text-[11px] font-semibold text-mid" aria-live="polite">
              {t.listening}
            </p>
          ) : notice ? (
            <p className="px-4 pb-1 text-center text-[11px] text-text-muted">{notice}</p>
          ) : null}

          <form
            className="px-3 pb-3 pt-1"
            onSubmit={(e) => {
              e.preventDefault();
              void sendQuestion(input);
            }}
          >
            <div className="composer-frame">
            <div className="composer-pill flex items-end gap-1 p-1.5">
              <input
                ref={fileRef}
                type="file"
                accept={ACCEPT}
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (file) void attachFile(file);
                }}
              />
              <button
                type="button"
                aria-label="Upload document"
                title="Upload"
                disabled={streaming}
                onClick={() => fileRef.current?.click()}
                className="icon-btn shrink-0 text-mid hover:bg-slate-100 disabled:opacity-40"
              >
                <UploadIcon />
              </button>
              <textarea
                ref={composerRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    void sendQuestion(input);
                  }
                }}
                disabled={streaming}
                placeholder={awaitingName ? t.placeholderName : t.placeholderChat}
                aria-label={awaitingName ? t.placeholderName : t.placeholderChat}
                className="composer-input min-w-0 flex-1 bg-transparent px-2 py-2 text-[13px] leading-[1.45] outline-none"
              />
              <button
                type="button"
                aria-label="Voice input"
                title="Microphone"
                onClick={toggleMic}
                className={[
                  "icon-btn shrink-0 text-mid hover:bg-slate-100",
                  listening ? "mic-listening bg-accent/20 text-deep" : "",
                ].join(" ")}
              >
                <MicIcon />
              </button>
              <button
                type="submit"
                aria-label="Send"
                disabled={streaming || !input.trim()}
                className="icon-btn shrink-0 bg-deep text-white disabled:opacity-40"
              >
                <SendIcon />
              </button>
            </div>
            </div>
          </form>
        </section>
      ) : null}

      {!open && showGreeting ? (
        <div className="greeting-bubble relative mr-2 max-w-[260px] px-4 py-3">
          <button
            type="button"
            aria-label="Dismiss greeting"
            onClick={closeGreeting}
            className="absolute right-2 top-2 flex h-5 w-5 items-center justify-center rounded-full bg-slate-200 text-[11px] text-slate-600"
          >
            ×
          </button>
          <p className="pr-4 text-[13px] font-medium leading-snug text-slate-800">{t.greeting}</p>
        </div>
      ) : null}

      {!open ? (
        <button
          type="button"
          className="launcher flex items-center justify-center"
          aria-label="Open NCGTC AI Assistant"
          onClick={openChat}
        >
          <img src={logoUrl} alt="" className="h-[78%] w-[78%] object-contain" />
        </button>
      ) : null}
    </div>
  );
}

function RefreshIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M20 12a8 8 0 10-2.2 5.4M20 12V6m0 6h-6"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

function MicIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
      <rect x="9" y="3" width="6" height="11" rx="3" stroke="currentColor" strokeWidth="2" />
      <path d="M6 11a6 6 0 0012 0M12 17v4" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

function SendIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path d="M4 12l16-8-6 16-2-7-8-1z" fill="currentColor" />
    </svg>
  );
}

function UploadIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M12 16V6M8 10l4-4 4 4M5 18h14"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
