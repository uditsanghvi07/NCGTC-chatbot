import { FormEvent, KeyboardEvent, useEffect, useLayoutEffect, useRef, useState } from "react";

type Props = {
  disabled?: boolean;
  highlight?: boolean;
  onSend: (message: string) => void;
  onAttach?: (file: File) => void;
};

const ACCEPT = ".pdf,.csv,.ppt,.pptx,.docx,.txt";
const COMPOSER_MAX_PX = 176;

function autosizeTextarea(el: HTMLTextAreaElement | null, maxPx = COMPOSER_MAX_PX) {
  if (!el) return;
  el.style.height = "auto";
  const next = Math.min(el.scrollHeight, maxPx);
  el.style.height = `${next}px`;
  el.style.overflowY = el.scrollHeight > maxPx ? "auto" : "hidden";
}

export function ChatInput({ disabled = false, highlight = false, onSend, onAttach }: Props) {
  const [value, setValue] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const canSend = value.trim().length > 0 && !disabled;

  useLayoutEffect(() => {
    autosizeTextarea(textareaRef.current);
  }, [value]);

  useEffect(() => {
    if (!highlight || disabled) return;
    textareaRef.current?.focus();
  }, [highlight, disabled]);

  useEffect(() => {
    function onWindowKeyDown(e: globalThis.KeyboardEvent) {
      if (disabled) return;
      const box = textareaRef.current;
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
        setValue((v) => v + e.key);
      } else if (e.key === "Backspace") {
        e.preventDefault();
        setValue((v) => v.slice(0, -1));
      }
    }
    window.addEventListener("keydown", onWindowKeyDown);
    return () => window.removeEventListener("keydown", onWindowKeyDown);
  }, [disabled]);

  function submit() {
    const text = value.trim();
    if (!text || disabled) return;
    onSend(text);
    setValue("");
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    submit();
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  }

  function onFilePicked(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (file && onAttach) onAttach(file);
  }

  return (
    <div className="px-4 pb-3 pt-1.5">
      <form
        onSubmit={onSubmit}
        className={[
          "composer-bar glass-panel-strong mx-auto max-w-3xl rounded-full px-2 py-1.5",
          highlight ? "composer-glow" : "",
        ].join(" ")}
      >
        <div className="flex items-end gap-1.5">
          <label className="sr-only" htmlFor="ncgtc-chat-input">
            Message
          </label>

          {onAttach ? (
            <>
              <input
                ref={fileInputRef}
                type="file"
                accept={ACCEPT}
                className="hidden"
                onChange={onFilePicked}
              />
              <button
                type="button"
                aria-label="Upload a document"
                title="Upload a document (PDF, DOCX, PPTX, CSV, TXT)"
                disabled={disabled}
                onClick={() => fileInputRef.current?.click()}
                className="btn-press btn-brand mb-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-full ring-2 ring-white/55 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <AttachIcon />
              </button>
            </>
          ) : null}

          <textarea
            ref={textareaRef}
            id="ncgtc-chat-input"
            rows={1}
            value={value}
            disabled={disabled}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Ask Your Question"
            aria-label="Message"
            className="composer-field max-h-44 min-h-[40px] w-full flex-1 resize-none overflow-hidden bg-transparent px-2 py-2 text-[15px] leading-[1.5] text-text placeholder:text-text-muted disabled:opacity-60"
          />

          <button
            type="submit"
            disabled={!canSend}
            aria-label="Send message"
            title="Send"
            className="btn-press btn-brand mb-0.5 flex h-10 w-10 shrink-0 items-center justify-center rounded-full disabled:cursor-not-allowed disabled:opacity-40"
          >
            <SendIcon />
          </button>
        </div>
      </form>
      <p className="mx-auto mt-2 max-w-3xl text-center text-[11px] text-text-muted">
        Answers are grounded in NCGTC published content and uploaded documents.
      </p>
    </div>
  );
}

function SendIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M3.4 11.2l16.3-7.2c.7-.3 1.4.4 1.1 1.1l-7.2 16.3c-.3.7-1.3.6-1.5-.2l-1.7-6.1-6.1-1.7c-.8-.2-.9-1.2-.2-1.5z"
        fill="currentColor"
      />
    </svg>
  );
}

function AttachIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M21.44 11.05 12.25 20.24a6 6 0 1 1-8.49-8.49l9.19-9.19a4 4 0 1 1 5.66 5.66l-9.2 9.19a2 2 0 1 1-2.83-2.83l8.49-8.48"
        stroke="white"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
