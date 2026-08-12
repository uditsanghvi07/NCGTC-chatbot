import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { setToken } from "../api";
import logoUrl from "../assets/ncgtc-logo.png";

export function Layout() {
  const navigate = useNavigate();

  return (
    <div className="relative min-h-screen overflow-hidden text-text">
      <div className="pointer-events-none absolute inset-0 flex items-center justify-center" aria-hidden>
        <img
          src={logoUrl}
          alt=""
          className="h-[70vmin] w-[70vmin] object-contain opacity-20 blur-[26px] saturate-125"
          draggable={false}
        />
      </div>
      <div className="relative z-10">
        <header
          className="border-b border-white/20 text-white shadow-[0_8px_28px_rgba(0,52,95,0.18)]"
          style={{
            background:
              "linear-gradient(120deg, rgba(0,76,131,0.92), rgba(26,111,173,0.88) 55%, rgba(245,166,35,0.75))",
            backdropFilter: "blur(16px)",
          }}
        >
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div className="flex items-center gap-3">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/20 p-1.5 ring-1 ring-white/30">
                <img src={logoUrl} alt="" className="h-full w-full object-contain" draggable={false} />
              </span>
              <div className="font-bold tracking-tight">NCGTC Admin</div>
            </div>
            <nav className="flex flex-wrap items-center gap-2 text-sm">
              <NavLink
                to="/sessions"
                className={({ isActive }) =>
                  `btn-press rounded-lg px-3 py-1.5 ${
                    isActive ? "bg-white/20 font-semibold" : "hover:bg-white/12"
                  }`
                }
              >
                Sessions
              </NavLink>
              <NavLink
                to="/documents"
                className={({ isActive }) =>
                  `btn-press rounded-lg px-3 py-1.5 ${
                    isActive ? "bg-white/20 font-semibold" : "hover:bg-white/12"
                  }`
                }
              >
                Documents
              </NavLink>
              <button
                type="button"
                className="btn-press rounded-lg px-3 py-1.5 hover:bg-white/12"
                onClick={() => {
                  setToken(null);
                  navigate("/login");
                }}
              >
                Sign out
              </button>
            </nav>
          </div>
        </header>
        <main className="mx-auto max-w-6xl px-4 py-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
