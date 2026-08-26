import { useState, type CSSProperties, type ReactNode } from "react";
import { BrandLogo } from "./BrandLogo";

type Props = {
  onSelect: (prompt: string) => void;
  onCompose?: () => void;
  disabled?: boolean;
  hideQuickLinks?: boolean;
};

type QuickLink = {
  id: string;
  label: string;
  prompt: string;
  icon: "products" | "policies" | "mli" | "financials" | "about" | "contact";
  tone: string;
};

const QUICK_LINKS: QuickLink[] = [
  {
    id: "products",
    label: "Products",
    prompt: "What credit guarantee products and schemes does NCGTC offer?",
    icon: "products",
    tone: "#1a6fad",
  },
  {
    id: "policies",
    label: "Policies",
    prompt: "What are NCGTC policies including ISMS and privacy?",
    icon: "policies",
    tone: "#0d9488",
  },
  {
    id: "mli",
    label: "MLI",
    prompt: "Who can join as a Member Lending Institution with NCGTC?",
    icon: "mli",
    tone: "#c2410c",
  },
  {
    id: "financials",
    label: "Financial",
    prompt: "What is NCGTC revenue and guarantee corpus?",
    icon: "financials",
    tone: "#15803d",
  },
  {
    id: "about",
    label: "About",
    prompt: "What does NCGTC do?",
    icon: "about",
    tone: "#004c83",
  },
  {
    id: "contact",
    label: "Contact",
    prompt: "How do I contact NCGTC?",
    icon: "contact",
    tone: "#d97706",
  },
];

function QuickIcon({ name, tone }: { name: QuickLink["icon"]; tone: string }) {
  const paths: Record<QuickLink["icon"], ReactNode> = {
    products: (
      <>
        <rect x="3" y="3" width="7.2" height="7.2" rx="1.4" fill={tone} opacity="0.22" />
        <rect x="13.8" y="3" width="7.2" height="7.2" rx="1.4" fill={tone} />
        <rect x="3" y="13.8" width="7.2" height="7.2" rx="1.4" fill={tone} />
        <rect x="13.8" y="13.8" width="7.2" height="7.2" rx="1.4" fill={tone} opacity="0.45" />
      </>
    ),
    policies: (
      <>
        <path
          d="M7.5 3.2h7.2L20 8.6v11.2A1.6 1.6 0 0 1 18.4 21.4H7.5A1.8 1.8 0 0 1 5.7 19.6V5A1.8 1.8 0 0 1 7.5 3.2Z"
          fill={tone}
          opacity="0.18"
        />
        <path
          d="M7.5 3.2h7.2L20 8.6v11.2A1.6 1.6 0 0 1 18.4 21.4H7.5A1.8 1.8 0 0 1 5.7 19.6V5A1.8 1.8 0 0 1 7.5 3.2Z"
          fill="none"
          stroke={tone}
          strokeWidth="1.8"
        />
        <path d="M14.7 3.2v5.4H20" fill="none" stroke={tone} strokeWidth="1.8" />
        <path d="M9 12.4h6.2M9 16h4.2" fill="none" stroke={tone} strokeWidth="1.8" />
      </>
    ),
    mli: (
      <>
        <rect x="4" y="8" width="16" height="12" rx="2" fill={tone} opacity="0.18" />
        <path
          d="M8 8V6.4A2.6 2.6 0 0 1 10.6 3.8h2.8A2.6 2.6 0 0 1 16 6.4V8"
          fill="none"
          stroke={tone}
          strokeWidth="1.85"
        />
        <rect x="4" y="8" width="16" height="12" rx="2" fill="none" stroke={tone} strokeWidth="1.85" />
        <path d="M4 13h16" stroke={tone} strokeWidth="1.85" />
      </>
    ),
    financials: (
      <>
        <path d="M4 19.4h16" stroke={tone} strokeWidth="1.9" />
        <rect x="5.8" y="11.2" width="3.2" height="6.4" rx="0.7" fill={tone} opacity="0.35" />
        <rect x="10.4" y="6.6" width="3.2" height="11" rx="0.7" fill={tone} />
        <rect x="15" y="13.2" width="3.2" height="4.4" rx="0.7" fill={tone} opacity="0.55" />
      </>
    ),
    about: (
      <>
        <circle cx="12" cy="12" r="9" fill={tone} opacity="0.16" />
        <circle cx="12" cy="12" r="9" fill="none" stroke={tone} strokeWidth="1.85" />
        <path d="M12 11.2v6.2" stroke={tone} strokeWidth="2.1" />
        <circle cx="12" cy="7.8" r="1.15" fill={tone} />
      </>
    ),
    contact: (
      <>
        <circle cx="12" cy="12" r="9" fill={tone} opacity="0.14" />
        <path
          d="M7.1 4.2 9.4 3.4c.5-.18 1 .12 1.2.62l1.05 2.5c.2.5 0 1.05-.42 1.32L9.8 9.4c.85 1.7 2.2 3.15 3.95 4l1.65-1.45c.32-.28.82-.48 1.32-.3l2.52 1.08c.5.2.78.72.58 1.22l-.78 2.35c-.18.5-.68.82-1.2.8C10.6 16.9 7.2 13.4 6.9 7.1c0-.5.28-1 .78-1.18Z"
          fill={tone}
        />
      </>
    ),
  };
  return (
    <span className="quick-icon-well" style={{ background: `${tone}18`, borderColor: `${tone}44` }}>
      <svg
        viewBox="0 0 24 24"
        className="quick-link-icon"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden
      >
        {paths[name]}
      </svg>
    </span>
  );
}

export function StarterPrompts({
  onSelect,
  onCompose,
  disabled = false,
  hideQuickLinks = false,
}: Props) {
  const [clicked, setClicked] = useState<string | null>(null);

  function handleSelect(prompt: string, id: string) {
    if (disabled) return;
    setClicked(id);
    window.setTimeout(() => {
      onSelect(prompt);
      setClicked(null);
    }, 260);
  }

  function startTyping() {
    onCompose?.();
    window.setTimeout(() => {
      const el = document.getElementById("ncgtc-chat-input") as HTMLTextAreaElement | null;
      el?.focus();
    }, 40);
  }

  return (
    <div className="home-empty flex h-full min-h-0 flex-col items-center justify-center overflow-hidden px-4 py-3">
      <div className="anim-rise w-full max-w-xl text-center">
        <div className="home-logo glass-panel-strong mx-auto flex h-11 w-11 items-center justify-center rounded-xl p-1.5">
          <BrandLogo size={32} />
        </div>
        <h1 className="mt-2.5 text-lg font-bold tracking-tight text-deep sm:text-xl">
          How can I help you today?
        </h1>
        <p className="home-empty-sub mx-auto mt-2 max-w-xl text-[14px] font-medium leading-[1.5] text-deep/80 sm:text-[15px]">
          Ask about our products, policies, credit guarantee schemes, or any other NCGTC information.
        </p>

        {hideQuickLinks ? null : (
          <>
        <p className="quick-links-kicker mt-4 text-left text-[10px] font-semibold tracking-[0.16em] text-text-muted">
          QUICK BUTTONS
        </p>

        <div className="starter-grid mt-3" aria-label="Quick buttons">
          {QUICK_LINKS.map((link, i) => {
            const isClicked = clicked === link.id;
            return (
              <button
                key={link.id}
                type="button"
                disabled={disabled}
                title={link.prompt}
                onClick={() => handleSelect(link.prompt, link.id)}
                style={
                  {
                    animationDelay: `${40 + i * 28}ms`,
                    "--quick-tone": link.tone,
                  } as CSSProperties
                }
                className={[
                  "quick-link-tile starter-chip glass-panel-strong",
                  isClicked ? "starter-chip--clicked" : "",
                ].join(" ")}
              >
                <QuickIcon name={link.icon} tone={link.tone} />
                <span>{link.label}</span>
              </button>
            );
          })}
        </div>

        <button
          type="button"
          disabled={disabled}
          onClick={startTyping}
          className="quick-link-other starter-chip glass-panel-strong mt-2.5"
        >
          <span className="quick-other-icon" aria-hidden>
            <AskIcon />
          </span>
          Please feel free to ask your question
        </button>
          </>
        )}
      </div>
    </div>
  );
}

function AskIcon() {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" aria-hidden>
      <path
        d="M5 6.2A2.2 2.2 0 0 1 7.2 4h9.6A2.2 2.2 0 0 1 19 6.2v7.1A2.2 2.2 0 0 1 16.8 15.5H11l-3.8 3.2V15.5H7.2A2.2 2.2 0 0 1 5 13.3V6.2Z"
        fill="#1a6fad"
        opacity="0.16"
      />
      <path
        d="M5 6.2A2.2 2.2 0 0 1 7.2 4h9.6A2.2 2.2 0 0 1 19 6.2v7.1A2.2 2.2 0 0 1 16.8 15.5H11l-3.8 3.2V15.5H7.2A2.2 2.2 0 0 1 5 13.3V6.2Z"
        stroke="#1a6fad"
        strokeWidth="1.7"
        strokeLinejoin="round"
      />
      <path
        d="M8.6 9.2h6.8M8.6 12.1h4.4"
        stroke="#d97706"
        strokeWidth="1.75"
        strokeLinecap="round"
      />
    </svg>
  );
}
