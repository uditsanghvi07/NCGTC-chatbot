import { FormEvent, useEffect, useState } from "react";
import type { SessionMeta } from "../lib/sessions";
import { BrandLogo } from "./BrandLogo";

type Props = {
  sessions: SessionMeta[];
  currentSessionId: string | null;
  displayName: string;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  onClearHistory?: () => void;
  onNameChange: (name: string) => void | Promise<void>;
  onNameDraft?: (name: string) => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
};

export function Sidebar({
  sessions,
  currentSessionId,
  displayName,
  onNewChat,
  onSelect,
  onDelete,
  onClearHistory,
  onNameChange,
  onNameDraft,
  mobileOpen,
  onCloseMobile,
}: Props) {
  const [nameDraft, setNameDraft] = useState(displayName);
  const [saving, setSaving] = useState(false);
  const [savedFlash, setSavedFlash] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);

  useEffect(() => {
    setNameDraft(displayName);
  }, [displayName]);

  async function saveName(e?: FormEvent) {
    e?.preventDefault();
    const next = nameDraft.trim();
    setSaving(true);
    setSavedFlash(false);
    try {
      await onNameChange(next);
      setNameDraft(next);
      setSavedFlash(true);
      window.setTimeout(() => setSavedFlash(false), 1800);
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      {mobileOpen ? (
        <button
          type="button"
          aria-label="Close menu"
          onClick={onCloseMobile}
          className="fixed inset-0 z-30 bg-[color-mix(in_srgb,var(--color-deep)_40%,transparent)] backdrop-blur-[2px] sm:hidden"
        />
      ) : null}
      <aside
        className={[
          "glass-sidebar z-40 flex h-full w-[288px] shrink-0 flex-col text-white",
          "fixed inset-y-0 left-0 sm:static sm:translate-x-0",
          mobileOpen ? "translate-x-0" : "-translate-x-full",
          "transition-transform duration-300 ease-out sm:transition-none",
        ].join(" ")}
      >
        <div className="border-b border-white/15 px-3 pb-3 pt-3.5">
          <div className="flex items-start gap-2.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white/15 p-1 ring-1 ring-white/25">
              <BrandLogo size={30} />
            </div>
            <div className="min-w-0">
              <div className="text-[14px] font-bold leading-tight tracking-tight">
                NCGTC Assistant
              </div>
              <div className="mt-0.5 text-[11px] leading-snug text-white/75">
                National Credit Guarantee Trustee Company
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={onNewChat}
            className="btn-press mt-3 flex w-full items-center justify-center gap-2 rounded-xl px-3 py-2 text-sm font-bold text-white shadow-[0_6px_18px_rgba(0,76,131,0.32)]"
            style={{
              background: "linear-gradient(135deg, #004c83 0%, #1a6fad 55%, #3d8ec4 100%)",
            }}
          >
            <PlusIcon />
            New chat
          </button>
        </div>

        <div className="border-b border-white/15 px-4 py-3">
          <label
            htmlFor="display-name"
            className="mb-1.5 block text-[11px] font-bold uppercase tracking-wide text-white/55"
          >
            Your name
          </label>
          <form onSubmit={(e) => void saveName(e)} className="flex items-center gap-1.5">
            <input
              id="display-name"
              value={nameDraft}
              onChange={(e) => {
                const next = e.target.value;
                setNameDraft(next);
                onNameDraft?.(next);
              }}
              placeholder="Enter here"
              maxLength={80}
              autoComplete="name"
              className="min-w-0 flex-1 rounded-xl border border-white/20 bg-white/10 px-3 py-2 text-[13px] text-white placeholder:text-white/40 outline-none transition-colors focus:border-[color:var(--color-accent)] focus:bg-white/16"
            />
            <button
              type="submit"
              disabled={saving}
              aria-label="Save name"
              title="Save name"
              className="btn-press flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[color:var(--color-accent)] text-[color:var(--color-deep)] disabled:opacity-50"
            >
              <CheckIcon />
            </button>
          </form>
          <p className="mt-1.5 min-h-[1rem] text-[11px] text-white/50" aria-live="polite">
            {saving
              ? "Saving…"
              : savedFlash || (displayName && nameDraft.trim() === displayName)
                ? `Saved as ${displayName}.`
                : "Click ✓ to save your name."}
          </p>
        </div>

        <div className="mt-1 flex min-h-0 flex-1 flex-col overflow-hidden">
          <div className="flex items-center justify-between gap-2 px-4 pb-2 pt-3">
            <div className="text-[11px] font-bold uppercase tracking-wide text-white/45">
              Recent chats
            </div>
            {sessions.length > 0 ? (
              <button
                type="button"
                onClick={() => setConfirmClear(true)}
                className="btn-press rounded-md px-1.5 py-0.5 text-[11px] font-semibold text-white/70 hover:bg-white/10 hover:text-white"
              >
                Clear all
              </button>
            ) : null}
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
            {confirmClear ? (
              <div
                role="alertdialog"
                aria-labelledby="clear-history-title"
                aria-describedby="clear-history-desc"
                className="mx-1 mb-3 rounded-xl border border-white/20 bg-white/10 px-3 py-3"
              >
                <p id="clear-history-title" className="text-[13px] font-semibold text-white">
                  Clear all recent chats?
                </p>
                <p id="clear-history-desc" className="mt-1 text-[12px] leading-snug text-white/70">
                  This removes the list from this device. It cannot be undone.
                </p>
                <div className="mt-3 flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setConfirmClear(false)}
                    className="btn-press flex-1 rounded-lg bg-white/15 px-2 py-1.5 text-[12px] font-semibold text-white hover:bg-white/25"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setConfirmClear(false);
                      onClearHistory?.();
                    }}
                    className="btn-press flex-1 rounded-lg bg-[#c2410c] px-2 py-1.5 text-[12px] font-semibold text-white hover:bg-[#9a3412]"
                  >
                    Yes, clear all
                  </button>
                </div>
              </div>
            ) : null}
            {sessions.length === 0 ? (
              <p className="px-2 py-3 text-sm leading-relaxed text-white/55">
                Start a conversation to see it listed here.
              </p>
            ) : (
              <ul className="space-y-0.5">
                {sessions.map((s) => {
                  const active = s.id === currentSessionId;
                  return (
                    <li key={s.id}>
                      <div
                        className={[
                          "group flex items-center gap-1 rounded-xl px-2.5 py-2 text-sm transition-all duration-200",
                          active
                            ? "bg-white/18 font-semibold ring-1 ring-white/25"
                            : "hover:bg-white/10",
                        ].join(" ")}
                      >
                        <button
                          type="button"
                          onClick={() => {
                            onSelect(s.id);
                            onCloseMobile();
                          }}
                          className="btn-press min-w-0 flex-1 truncate text-left text-white/95"
                          title={s.title}
                        >
                          {s.title || "New chat"}
                        </button>
                        <button
                          type="button"
                          aria-label={`Remove "${s.title}" from this list`}
                          title="Remove this chat from the list"
                          onClick={(e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            onDelete(s.id);
                          }}
                          className="btn-press shrink-0 rounded-lg p-1.5 text-white/80 hover:bg-white/15 hover:text-white"
                        >
                          <TrashIcon />
                        </button>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>

        <div className="border-t border-white/15 px-4 py-3">
          <p className="text-[11px] leading-[1.45] text-white/45">
            Trash removes a chat from this device only. Session records stay on the server for
            NCGTC staff review.
          </p>
        </div>
      </aside>
    </>
  );
}

function PlusIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path d="M12 5v14M5 12h14" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M5 12.5l4.5 4.5L19 7"
        stroke="currentColor"
        strokeWidth="2.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function TrashIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M4 7h16M9 7V5a1 1 0 011-1h4a1 1 0 011 1v2m-8 0l1 12a1 1 0 001 1h6a1 1 0 001-1l1-12"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
