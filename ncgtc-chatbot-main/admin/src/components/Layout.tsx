import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { setToken } from "../api";
import logoUrl from "../assets/ncgtc-logo.png";
import { staffPrefix, staffTo } from "../staffPath";

export function Layout() {
  const navigate = useNavigate();

  return (
    <div className="admin-shell">
      <div className="admin-shell__orb admin-shell__orb--gold" aria-hidden />
      <div className="admin-shell__orb admin-shell__orb--blue" aria-hidden />
      <div className="admin-shell__orb admin-shell__orb--teal" aria-hidden />

      <header className="admin-glass-header">
        <div className="admin-glass-header__inner">
          <div className="admin-brand">
            <span className="admin-brand__mark">
              <img src={logoUrl} alt="" draggable={false} />
            </span>
            <div className="admin-brand__name">NCGTC Admin</div>
          </div>
          <nav className="admin-nav">
            {staffPrefix() ? (
              <NavLink to="/" className="admin-nav__link">
                Chat
              </NavLink>
            ) : null}
            <NavLink
              to={staffTo("/sessions")}
              className={({ isActive }) => `admin-nav__link${isActive ? " is-active" : ""}`}
            >
              Sessions
            </NavLink>
            <NavLink
              to={staffTo("/documents")}
              className={({ isActive }) => `admin-nav__link${isActive ? " is-active" : ""}`}
            >
              Documents
            </NavLink>
            <button
              type="button"
              className="admin-nav__link"
              onClick={() => {
                setToken(null);
                navigate(staffTo("/login"));
              }}
            >
              Sign out
            </button>
          </nav>
        </div>
      </header>

      <main className="admin-shell__main">
        <Outlet />
      </main>
    </div>
  );
}
