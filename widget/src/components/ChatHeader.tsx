import { BrandLogo } from "./BrandLogo";

type Props = {
  streaming?: boolean;
  onOpenMenu: () => void;
};

export function ChatHeader({ streaming = false, onOpenMenu }: Props) {
  return (
    <header className="glass-header flex items-center gap-3 px-4 py-3">
      <button
        type="button"
        aria-label="Open chat history"
        onClick={onOpenMenu}
        className="btn-press rounded-xl p-2 text-deep hover:bg-white/50 sm:hidden"
      >
        <MenuIcon />
      </button>
      <div className="hidden h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white/55 p-1 ring-1 ring-white/60 sm:flex">
        <BrandLogo size={28} />
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-[15px] font-bold leading-tight text-deep">
          NCGTC Assistant
        </div>
        <div className="mt-0.5 flex items-center gap-1.5 text-xs text-text-muted">
          <span
            className={[
              "inline-block h-1.5 w-1.5 rounded-full",
              streaming
                ? "bg-[color:var(--color-accent)] animate-[softPulse_1.2s_ease-in-out_infinite]"
                : "bg-teal",
            ].join(" ")}
            aria-hidden
          />
          <span>{streaming ? "Generating response…" : "Online"}</span>
        </div>
      </div>
    </header>
  );
}

function MenuIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden>
      <path
        d="M4 6h16M4 12h16M4 18h16"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
    </svg>
  );
}
