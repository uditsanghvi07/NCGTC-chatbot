import { QUICK_ACTIONS, type Lang } from "../lib/copy";

type Props = {
  lang: Lang;
  disabled?: boolean;
  onPick: (prompt: string) => void;
  onOther: () => void;
};

export function QuickButtons({ lang, disabled, onPick, onOther }: Props) {
  return (
    <div className="pl-9">
      <p className="mb-2 text-[10px] font-bold uppercase tracking-[0.14em] text-text-muted">
        {lang === "hi" ? "त्वरित लिंक" : "Quick links"}
      </p>
      <div className="grid grid-cols-3 gap-1.5">
        {QUICK_ACTIONS.map((item) => (
          <button
            key={item.id}
            type="button"
            disabled={disabled}
            onClick={() => onPick(item.prompt)}
            className="quick-3d flex flex-col items-center px-1 py-1.5 disabled:opacity-50"
          >
            <span className="quick-3d__icon">
              <MiniGlyph id={item.id} />
            </span>
            <span className="quick-label mt-1 text-center text-[9px] font-bold leading-tight text-deep">
              {lang === "hi" ? item.labelHi : item.labelEn}
            </span>
          </button>
        ))}
      </div>
      <button
        type="button"
        disabled={disabled}
        onClick={onOther}
        className="quick-3d mt-1.5 flex w-full items-center justify-center gap-2 px-2 py-1.5 disabled:opacity-50"
      >
        <span className="quick-3d__icon">
          <MiniGlyph id="other" />
        </span>
        <span className="quick-label text-[10px] font-bold text-deep">
          {lang === "hi" ? "अन्य — अपना प्रश्न लिखें" : "Other — ask your own question"}
        </span>
      </button>
    </div>
  );
}

function MiniGlyph({ id }: { id: string }) {
  const gid = `ncgtc-tone-${id}`;
  const stroke = `url(#${gid})`;
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden>
      <defs>
        <linearGradient id={gid} x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#004c83" />
          <stop offset="52%" stopColor="#1a6fad" />
          <stop offset="100%" stopColor="#f5a623" />
        </linearGradient>
      </defs>
      <GlyphPath id={id} stroke={stroke} />
    </svg>
  );
}

function GlyphPath({ id, stroke }: { id: string; stroke: string }) {
  const common = { stroke, strokeWidth: 1.9, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };

  switch (id) {
    case "about":
      return (
        <>
          <circle cx="12" cy="12" r="8.2" {...common} />
          <path d="M12 10.2v5.6M12 7.6h.01" {...common} />
        </>
      );
    case "schemes":
      return (
        <>
          <rect x="4" y="5" width="7" height="7" rx="1.4" {...common} />
          <rect x="13" y="5" width="7" height="7" rx="1.4" {...common} />
          <rect x="4" y="14" width="7" height="7" rx="1.4" {...common} />
          <rect x="13" y="14" width="7" height="7" rx="1.4" {...common} />
        </>
      );
    case "eclgs":
      return (
        <>
          <path d="M12 3.5l7 3v5.4c0 4.1-2.9 7.2-7 8.6-4.1-1.4-7-4.5-7-8.6V6.5l7-3z" {...common} />
          <path d="M9.2 12.1l1.9 1.9 3.7-3.8" {...common} />
        </>
      );
    case "financials":
      return <path d="M5 18V9.5M10 18V7M15 18v-7.5M20 18V5.5" {...common} />;
    case "eligibility":
      return (
        <>
          <rect x="5" y="4" width="14" height="16" rx="2" {...common} />
          <path d="M8.5 10.2l2 2 4.5-4.6M8.2 16.2h7.6" {...common} />
        </>
      );
    case "policies":
      return (
        <>
          <path d="M8 4.5h6.2L18.5 9v10.5A1.5 1.5 0 0117 21H8a1.5 1.5 0 01-1.5-1.5v-14A1.5 1.5 0 018 4.5z" {...common} />
          <path d="M14 4.8V9h4.2" {...common} />
        </>
      );
    case "reports":
      return (
        <>
          <path d="M7 5h10v14H7z" {...common} />
          <path d="M9.5 9h5M9.5 12.5h5M9.5 16h3.2" {...common} />
        </>
      );
    case "contact":
      return (
        <path
          d="M8.2 4.8h2.4l1 3.2-1.6 1a11 11 0 005 5l1-1.6 3.2 1v2.4c0 .7-.6 1.3-1.3 1.3C9.8 17.1 6.9 14.2 6.9 6.1c0-.7.6-1.3 1.3-1.3z"
          {...common}
        />
      );
    case "careers":
      return (
        <>
          <rect x="4.5" y="9" width="15" height="10.5" rx="1.8" {...common} />
          <path d="M9 9V7.2a3 3 0 016 0V9" {...common} />
          <path d="M4.5 13.2h15" {...common} />
        </>
      );
    default:
      return (
        <>
          <circle cx="7" cy="12" r="1.6" fill={stroke} stroke="none" />
          <circle cx="12" cy="12" r="1.6" fill={stroke} stroke="none" />
          <circle cx="17" cy="12" r="1.6" fill={stroke} stroke="none" />
        </>
      );
  }
}
