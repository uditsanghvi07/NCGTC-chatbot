import { getToken } from "../../../admin/src/api";
import { BrandLogo } from "./BrandLogo";

type Props = {
  onOpenMenu: () => void;
};

export function ChatHeader({ onOpenMenu }: Props) {
  const adminHref = getToken() ? "/staff/sessions" : "/staff/login";

  return (
    <header className="glass-header flex items-center gap-2.5 px-4 py-2">
      <button
        type="button"
        aria-label="Open chat history"
        onClick={onOpenMenu}
        className="rounded-xl p-2 text-deep hover:bg-white/50 sm:hidden"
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
      </div>
      <a
        href={adminHref}
        aria-label="Open Admin Panel"
        className="shrink-0 truncate text-[15px] font-bold leading-tight text-deep hover:underline"
      >
        Admin Panel
      </a>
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
