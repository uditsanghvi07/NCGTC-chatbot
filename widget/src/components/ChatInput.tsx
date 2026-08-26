import { FormEvent, KeyboardEvent, useRef, useState } from "react";

type Props = {
  disabled?: boolean;
  onSend: (message: string) => void;
  onAttach?: (file: File) => void;
};

const ACCEPT = ".pdf,.csv,.ppt,.pptx,.docx,.txt";

export function ChatInput({ disabled = false, onSend, onAttach }: Props) {
  const [value, setValue] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const canSend = value.trim().length > 0 && !disabled;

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
    <div className="px-4 pb-4 pt-2">
      <form
        onSubmit={onSubmit}
        className="glass-panel-strong mx-auto max-w-3xl rounded-2xl p-2"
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
                className="btn-press mb-0.5 flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white shadow-[0_4px_14px_rgba(0,76,131,0.22)] disabled:cursor-not-allowed disabled:opacity-40"
                style={{
                  background:
                    "linear-gradient(135deg, #1a6fad 0%, #3d8ec4 55%, #5aa3d4 100%)",
                }}
              >
                <AttachIcon />
              </button>
            </>
          ) : null}

          <textarea
            id="ncgtc-chat-input"
            rows={1}
            value={value}
            disabled={disabled}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Ask about a guarantee scheme, or attach a document"
            className="max-h-32 min-h-[44px] w-full flex-1 resize-none bg-transparent px-2 py-2.5 text-[15px] leading-[1.5] text-text outline-none placeholder:text-text-muted disabled:opacity-60"
          />

          <button
            type="submit"
            disabled={!canSend}
            aria-label="Send message"
            title="Send"
            className="btn-press btn-brand mb-0.5 flex h-11 w-11 shrink-0 items-center justify-center rounded-xl disabled:cursor-not-allowed disabled:opacity-40"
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
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M8 3.5h5.2L18 8.3V19a1.5 1.5 0 01-1.5 1.5h-11A1.5 1.5 0 014 19V5A1.5 1.5 0 015.5 3.5H8z"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path
        d="M13 3.5V8h4.5"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M12 17.2V11.5M9.6 13.6L12 11.2l2.4 2.4"
        stroke="currentColor"
        strokeWidth="1.7"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
