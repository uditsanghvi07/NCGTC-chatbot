import { BrandLogo } from "./BrandLogo";
import { SourcePill } from "./SourcePill";

export type ChatRole = "user" | "assistant";

export type MessageBubbleProps = {
  role: ChatRole;
  content: string;
  streaming?: boolean;
  sourceTitle?: string;
  sourceUrl?: string;
  sources?: { title: string; url?: string }[];
  sessionId?: string;
  error?: string;
  onRetry?: () => void;
};

export function MessageBubble({
  role,
  content,
  streaming = false,
  sourceTitle,
  sourceUrl,
  sources,
  sessionId,
  error,
  onRetry,
}: MessageBubbleProps) {
  const isUser = role === "user";
  const waiting = streaming && !isUser && !content.trim();
  const typing = streaming && !isUser && Boolean(content.trim());
  const sourceList = (
    sources?.length ? sources : sourceTitle ? [{ title: sourceTitle, url: sourceUrl }] : []
  ).filter((s) => s.title);

  return (
    <div className={`anim-rise flex w-full ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`flex max-w-[min(100%,42rem)] flex-col gap-1.5 ${
          isUser ? "items-end" : "items-start"
        }`}
      >
        <div
          className={`mb-0.5 flex items-center gap-2 px-0.5 ${
            isUser ? "flex-row-reverse" : ""
          }`}
        >
          {isUser ? (
            <span
              className="flex h-7 w-7 items-center justify-center rounded-full text-white shadow-[0_2px_8px_rgba(0,76,131,0.22)] ring-1 ring-white/70"
              style={{ background: "var(--gradient-brand)" }}
              aria-hidden
            >
              <UserIcon />
            </span>
          ) : (
            <span
              className={[
                "flex h-7 w-7 items-center justify-center rounded-full bg-white/70 p-0.5 ring-1 ring-white/80",
                streaming ? "typing-avatar-glow" : "",
              ].join(" ")}
            >
              <BrandLogo size={22} />
            </span>
          )}
          <span className="text-xs font-bold text-text-muted">
            {isUser ? "You" : streaming ? "Assistant is thinking…" : "Assistant"}
          </span>
        </div>

        <div
          className={[
            "relative overflow-hidden px-4 py-3 text-[15px] leading-[1.55]",
            isUser
              ? "rounded-2xl rounded-br-md text-white shadow-[0_8px_24px_rgba(0,76,131,0.22)]"
              : "glass-panel-strong rounded-2xl rounded-tl-md text-text",
            waiting ? "min-w-[4.75rem]" : "",
          ].join(" ")}
          style={isUser ? { background: "var(--gradient-brand)" } : undefined}
          aria-live={!isUser && streaming ? "polite" : undefined}
          aria-busy={waiting || undefined}
        >
          {waiting ? (
            <TypingIndicator />
          ) : (
            <p className="whitespace-pre-wrap">
              {linkify(content, isUser)}
              {typing ? <span className="streaming-caret" aria-hidden /> : null}
            </p>
          )}

          {streaming && !isUser ? (
            <span className="streaming-bar" aria-hidden>
              <span className="streaming-bar__shine" />
            </span>
          ) : null}
        </div>

        {error && !isUser ? (
          <div className="glass-panel rounded-xl px-3 py-2 text-sm text-text">
            <p className="text-[color:var(--color-error-muted)]">{error}</p>
            {onRetry ? (
              <button
                type="button"
                onClick={onRetry}
                className="btn-press mt-1 font-bold text-mid underline-offset-2 hover:text-deep hover:underline"
              >
                Retry
              </button>
            ) : null}
          </div>
        ) : null}

        {!isUser && !streaming && sourceList.length ? (
          <div className="flex max-w-full flex-col gap-1.5">
            {sourceList.slice(0, 2).map((s) => (
              <SourcePill
                key={`${s.title}-${s.url || ""}`}
                title={s.title}
                url={s.url}
                sessionId={sessionId}
              />
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function linkify(text: string, isUser = false) {
  const parts = text.split(/(https?:\/\/[^\s<>"']+)/g);
  return parts.map((part, i) => {
    if (!/^https?:\/\//i.test(part)) return <span key={i}>{part}</span>;
    const href = part
      .replace(/[),.;]+$/, "")
      .replace(/:\/\/(?:www\.)?ncgtc\.in\/+/gi, "://www.ncgtc.in/")
      .replace(/([^:]\/)\/+/g, "$1");
    return (
      <a
        key={i}
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        className={[
          "break-all font-bold underline underline-offset-2",
          isUser
            ? "text-white decoration-white/90 hover:text-[#ffe7b0] hover:decoration-[#ffe7b0]"
            : "text-mid hover:text-deep",
        ].join(" ")}
      >
        {href}
      </a>
    );
  });
}

function TypingIndicator() {
  return (
    <div className="typing-indicator" role="status" aria-label="Assistant is responding">
      <span className="typing-dot" />
      <span className="typing-dot" />
      <span className="typing-dot" />
    </div>
  );
}

function UserIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="8" r="3.4" stroke="currentColor" strokeWidth="1.8" />
      <path
        d="M5.2 18.8c1.4-2.6 3.7-4 6.8-4s5.4 1.4 6.8 4"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
    </svg>
  );
}
