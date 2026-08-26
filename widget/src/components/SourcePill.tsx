import type { MouseEvent } from "react";
import { apiUrl } from "../api/baseUrl";

type Props = {
  title: string;
  url?: string;
  /** Current chat session — used to resolve filename → file when url is missing. */
  sessionId?: string;
};

/**
 * Clickable source chip — opens the document in a NEW browser tab only.
 * Never navigates the chat tab (so the session stays intact).
 */
export function SourcePill({ title, url, sessionId }: Props) {
  const className =
    "btn-press inline-flex max-w-full items-center gap-1.5 truncate rounded-full border border-[color-mix(in_srgb,var(--color-accent)_45%,white)] bg-[color-mix(in_srgb,var(--color-cream)_75%,white)] px-2.5 py-1 text-[12px] font-bold text-deep hover:border-[color:var(--color-mid)] hover:bg-white cursor-pointer underline-offset-2 hover:underline";

  async function openSource(e: MouseEvent<HTMLButtonElement>) {
    // Stop any parent handlers; never let this affect the chat route/session.
    e.preventDefault();
    e.stopPropagation();

    // Open a blank tab immediately while we still have the user-gesture
    // (required after an await). Chat tab is never touched.
    const newTab = window.open("about:blank", "_blank");
    if (!newTab) {
      window.alert(
        `Browser blocked opening "${title}" in a new tab. Allow pop-ups for this site, then try again. Your chat was not changed.`,
      );
      return;
    }

    try {
      newTab.document.title = `Opening ${title}…`;
    } catch {
      /* cross-origin after navigate — ignore */
    }

    let openUrl = (url || "").trim();

    if (!openUrl && title && sessionId) {
      try {
        const res = await fetch(
          apiUrl(
            `/chat/documents/resolve?filename=${encodeURIComponent(title)}&session_id=${encodeURIComponent(sessionId)}`,
          ),
        );
        if (res.ok) {
          const data = (await res.json()) as { url?: string };
          openUrl = (data.url || "").trim();
        }
      } catch {
        /* fall through */
      }
    }

    if (!openUrl) {
      newTab.close();
      window.alert(
        `Could not open "${title}". Ask about the document again, then click the source. Your chat was not changed.`,
      );
      return;
    }

    const href = openUrl.startsWith("http")
      ? openUrl
      : new URL(openUrl, window.location.origin).href;

    // Navigate only the new tab — never this chat window.
    try {
      newTab.location.href = href;
    } catch {
      // Fallback: programmatic <a target=_blank> (still does not touch chat tab).
      newTab.close();
      const a = document.createElement("a");
      a.href = href;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.style.display = "none";
      document.body.appendChild(a);
      a.click();
      a.remove();
    }
  }

  return (
    <button
      type="button"
      className={className}
      title={`Open ${title} in a new tab`}
      onClick={(e) => void openSource(e)}
    >
      <FileIcon />
      <span className="truncate">{title}</span>
    </button>
  );
}

function FileIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden className="shrink-0 opacity-70">
      <path
        d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9l-5-6Z"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <path d="M14 3v6h6" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
    </svg>
  );
}
