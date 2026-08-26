import logoUrl from "../assets/ncgtc-logo.png";

const NAV = [
  "Home",
  "About Us",
  "Products",
  "Policies",
  "Publications",
  "Tenders",
  "Careers",
  "Contact Us",
];

const PRODUCTS = [
  "Emergency Credit Line Guarantee Scheme (ECLGS) 5.0",
  "Credit Guarantee Fund for Micro Units (CGFMU)",
  "Credit Guarantee Fund Scheme for Educational Loans",
  "Credit Guarantee Scheme for Startups (CGSS)",
  "Mutual Credit Guarantee Scheme for MSMEs",
];

const QUICK = [
  { title: "Financials", icon: "growth" },
  { title: "Policies", icon: "shield" },
  { title: "Publication", icon: "announce" },
  { title: "Circular", icon: "globe" },
  { title: "Tender", icon: "handshake" },
  { title: "Career", icon: "stairs" },
] as const;

export function DummyWebsite() {
  return (
    <div className="site-canvas relative">
      <div className="social-rail hidden md:flex">
        <RailIcon color="#1877f2" label="Facebook" />
        <RailIcon color="#1da1f2" label="X" />
        <RailIcon color="#e1306c" label="Instagram" />
        <RailIcon color="#0a66c2" label="LinkedIn" />
      </div>

      <div className="utility-bar relative z-10">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-1.5">
          <button type="button" className="opacity-90 hover:opacity-100">
            Skip to Main Content
          </button>
          <div className="flex items-center gap-3">
            <span className="tracking-tight">A+ A A-</span>
            <span className="inline-flex h-4 w-8 items-center rounded-full bg-white/30 px-0.5">
              <span className="h-3 w-3 rounded-full bg-white" />
            </span>
            <span>English</span>
            <span>Sitemap</span>
          </div>
        </div>
      </div>

      <header className="relative z-10 border-b border-[#e6eef5] bg-white/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 px-4 py-3">
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <img src={logoUrl} alt="NCGTC" className="h-14 w-14 object-contain" />
            <div>
              <div className="text-[13px] font-extrabold leading-tight text-deep">एनसीजीटीसी</div>
              <div className="text-lg font-extrabold tracking-wide text-deep">NCGTC</div>
              <div className="text-[11px] font-semibold text-text-muted">
                National Credit Guarantee Trustee Company
              </div>
            </div>
          </div>
          <div className="search-pill flex min-w-[240px] flex-1 items-center overflow-hidden rounded-full">
            <input
              readOnly
              placeholder="Search here"
              className="w-full bg-transparent px-4 py-2.5 text-sm outline-none"
            />
            <span className="m-1 flex h-9 w-9 items-center justify-center rounded-full bg-deep text-white">
              <SearchIcon />
            </span>
          </div>
          <button type="button" className="login-pill rounded-full px-5 py-2.5 text-sm font-bold text-white">
            Login
          </button>
        </div>
      </header>

      <nav className="nav-bar relative z-10 text-white">
        <div className="mx-auto flex max-w-6xl items-center gap-1 overflow-x-auto px-4 py-2.5 text-[13px] font-semibold">
          <span className="mr-1 rounded-md bg-white/15 px-2 py-1">⌂</span>
          {NAV.map((item) => (
            <span key={item} className="whitespace-nowrap rounded-md px-3 py-1 hover:bg-white/10">
              {item}
              {item !== "Home" && item !== "Tenders" && item !== "Careers" && item !== "Contact Us" ? (
                <span className="ml-1 text-[10px] opacity-70">▾</span>
              ) : null}
            </span>
          ))}
        </div>
      </nav>

      <div className="ticker relative z-10">
        <div className="mx-auto flex max-w-6xl items-center gap-3 overflow-hidden px-4 py-2 text-[13px]">
          <span className="rounded bg-accent px-2 py-0.5 text-[11px] font-extrabold text-deep">NEWS</span>
          <p className="truncate font-medium text-deep">
            NCGTC continues to expand responsible credit access through guarantee schemes for MSMEs,
            education, startups, agriculture and underserved segments.
          </p>
        </div>
      </div>

      <main className="relative z-10 mx-auto max-w-6xl px-4 pb-28 pt-8">
        <section className="hero-panel overflow-hidden rounded-3xl p-8 text-white shadow-[0_20px_50px_rgba(0,52,95,0.22)] md:p-12">
          <p className="text-xs font-bold uppercase tracking-[0.2em] text-accent-soft">
            Government of India · Ministry of Finance
          </p>
          <h1 className="mt-3 max-w-2xl text-3xl font-extrabold leading-tight md:text-4xl">
            Enabling credit. Building trust. Supporting India&apos;s growth.
          </h1>
          <p className="mt-4 max-w-xl text-sm leading-relaxed text-white/85">
            NCGTC is a Government of India company that acts as trustee and operator of credit
            guarantee funds — helping banks and NBFCs lend with confidence to MSMEs, students,
            startups and other underserved borrowers.
          </p>
          <div className="mt-6 flex flex-wrap gap-3">
            <a
              href="https://www.ncgtc.in/"
              target="_blank"
              rel="noreferrer"
              className="rounded-full bg-accent px-5 py-2.5 text-sm font-extrabold text-deep"
            >
              Official website
            </a>
            <span className="rounded-full border border-white/30 px-5 py-2.5 text-sm font-semibold">
              14+ guarantee schemes
            </span>
          </div>
        </section>

        <h2 className="mt-10 text-xl font-extrabold text-deep">Our Products</h2>
        <div className="mt-4 grid gap-4 md:grid-cols-3">
          {PRODUCTS.slice(0, 3).map((name) => (
            <article key={name} className="scheme-card flex flex-col items-center p-6 text-center">
              <h3 className="min-h-[4.5rem] text-[15px] font-extrabold leading-snug text-deep">{name}</h3>
              <button type="button" className="view-more mt-4 rounded-full px-6 py-2 text-sm font-bold text-white">
                View More
              </button>
            </article>
          ))}
        </div>
        <div className="mt-4 flex justify-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-accent" />
          <span className="h-2.5 w-2.5 rounded-full bg-[#9ec4de]" />
          <span className="h-2.5 w-2.5 rounded-full bg-[#9ec4de]" />
          <span className="h-2.5 w-2.5 rounded-full bg-[#9ec4de]" />
        </div>

        <div className="mt-10 grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
          {QUICK.map((item) => (
            <div key={item.title} className="quick-tile flex flex-col items-center px-3 py-5">
              <QuickGlyph kind={item.icon} />
              <div className="mt-3 text-center text-[13px] font-extrabold text-deep">{item.title}</div>
            </div>
          ))}
        </div>

        <section className="mt-12 grid gap-8 md:grid-cols-2">
          <div className="rounded-2xl bg-white p-7 shadow-[0_12px_32px_rgba(0,52,95,0.08)]">
            <p className="text-xs font-bold uppercase tracking-wider text-accent">About Us</p>
            <h2 className="mt-1 text-2xl font-extrabold text-deep">
              National Credit Guarantee Trustee Company Ltd
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-text-muted">
              Incorporated in 2014, NCGTC functions as an umbrella organisation for credit guarantee
              schemes of the Government of India. Its digital platforms support guarantee issuance,
              claims and transparency for Member Lending Institutions across the country.
            </p>
          </div>
          <div className="rounded-2xl bg-white p-7 shadow-[0_12px_32px_rgba(0,52,95,0.08)]">
            <p className="text-xs font-bold uppercase tracking-wider text-accent">Latest</p>
            <h2 className="mt-1 text-2xl font-extrabold text-deep">What&apos;s New</h2>
            <ul className="mt-3 space-y-2 text-sm text-text-muted">
              <li>Annual Report FY 2024–25 — financial overview and scheme performance.</li>
              <li>ISO/IEC 27001:2022 information-security certification upgrade.</li>
              <li>New schemes including CGS-NPF and MCGS-MSME.</li>
            </ul>
          </div>
        </section>
      </main>

      <footer className="site-footer relative z-10 text-white/80">
        <div className="mx-auto grid max-w-6xl gap-8 px-4 py-12 md:grid-cols-4">
          <div>
            <div className="font-extrabold text-white">Company</div>
            <p className="mt-3 text-sm leading-relaxed">
              1410, 14th floor, Parinee Crescenzo, Bandra Kurla Complex, Bandra East, Mumbai —
              400051.
            </p>
          </div>
          <div>
            <div className="font-extrabold text-white">Important Links</div>
            <p className="mt-3 text-sm">Financials · Publications · Circulars · Products</p>
          </div>
          <div>
            <div className="font-extrabold text-white">User Login</div>
            <p className="mt-3 text-sm">ECLGS Login · MLI Login · NCGTC Staff Login</p>
          </div>
          <div>
            <div className="font-extrabold text-white">This page</div>
            <p className="mt-3 text-sm">
              Demo portal for NCGTC AI Assistant. Official site:{" "}
              <a className="text-accent-soft underline" href="https://www.ncgtc.in/" target="_blank" rel="noreferrer">
                ncgtc.in
              </a>
            </p>
          </div>
        </div>
        <div className="border-t border-white/10 px-4 py-4 text-center text-xs text-white/50">
          © 2026 NCGTC. Demo website for chatbot preview — not the live production site.
        </div>
      </footer>
    </div>
  );
}

function RailIcon({ color, label }: { color: string; label: string }) {
  return (
    <span
      className="flex h-9 w-9 items-center justify-center text-[11px] font-bold text-white"
      style={{ background: color }}
      title={label}
    >
      {label[0]}
    </span>
  );
}

function SearchIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="11" cy="11" r="6.5" stroke="currentColor" strokeWidth="2" />
      <path d="M16 16l5 5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

function QuickGlyph({ kind }: { kind: (typeof QUICK)[number]["icon"] }) {
  if (kind === "growth") {
    return (
      <svg width="56" height="56" viewBox="0 0 64 64" aria-hidden>
        <circle cx="32" cy="32" r="30" fill="#fff6e8" />
        <path d="M12 44h8v-10h8v-12h8v-8h8" stroke="#1a6fad" strokeWidth="4" fill="none" />
        <path d="M38 14h12v12" stroke="#22a45a" strokeWidth="4" fill="none" />
        <path d="M50 14L36 28" stroke="#22a45a" strokeWidth="4" />
      </svg>
    );
  }
  if (kind === "shield") {
    return (
      <svg width="56" height="56" viewBox="0 0 64 64" aria-hidden>
        <circle cx="32" cy="32" r="30" fill="#eef6ff" />
        <rect x="18" y="16" width="22" height="28" rx="3" fill="#cfe0f2" stroke="#1a6fad" />
        <path d="M34 18l16 6v12c0 8-7 14-16 16-9-2-16-8-16-16V24l16-6z" fill="#3d8ec4" opacity="0.9" />
        <path d="M38 30l4 4 8-9" stroke="#fff" strokeWidth="3" fill="none" />
      </svg>
    );
  }
  if (kind === "announce") {
    return (
      <svg width="56" height="56" viewBox="0 0 64 64" aria-hidden>
        <circle cx="32" cy="32" r="30" fill="#fff1f1" />
        <rect x="12" y="22" width="18" height="22" rx="2" fill="#fff" stroke="#c45c5c" />
        <path d="M30 26l20-8v28l-20-8v-12z" fill="#e24a4a" />
        <circle cx="21" cy="30" r="2" fill="#c45c5c" />
      </svg>
    );
  }
  if (kind === "globe") {
    return (
      <svg width="56" height="56" viewBox="0 0 64 64" aria-hidden>
        <circle cx="32" cy="32" r="30" fill="#e9f8ef" />
        <circle cx="32" cy="32" r="16" fill="#3db8d0" />
        <ellipse cx="32" cy="32" rx="7" ry="16" fill="none" stroke="#fff" strokeWidth="2" />
        <path d="M16 32h32M20 24h24M20 40h24" stroke="#1a6fad" strokeWidth="2" />
        <path d="M24 18c8 8 8 20 0 28" stroke="#22a45a" strokeWidth="3" fill="none" />
      </svg>
    );
  }
  if (kind === "handshake") {
    return (
      <svg width="56" height="56" viewBox="0 0 64 64" aria-hidden>
        <circle cx="32" cy="32" r="30" fill="#fff6e8" />
        <rect x="16" y="14" width="20" height="26" rx="2" fill="#fff" stroke="#1a6fad" />
        <path d="M20 22h12M20 27h10M20 32h8" stroke="#f5a623" strokeWidth="2" />
        <path d="M18 44c6-8 22-8 28 0" stroke="#004c83" strokeWidth="5" fill="none" />
        <path d="M18 44c6-8 10-6 14 0" stroke="#f5a623" strokeWidth="5" fill="none" />
      </svg>
    );
  }
  return (
    <svg width="56" height="56" viewBox="0 0 64 64" aria-hidden>
      <circle cx="32" cy="32" r="30" fill="#eef6ff" />
      <path d="M16 46h8V36h8V26h8V16h8" stroke="#1a6fad" strokeWidth="5" fill="none" />
      <circle cx="44" cy="16" r="4" fill="#e24a4a" />
      <circle cx="22" cy="40" r="4" fill="#1a6fad" />
    </svg>
  );
}
