import { FormEvent, useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { getToken, login } from "../api";
import logoUrl from "../assets/ncgtc-logo.png";
import { staffTo } from "../staffPath";

/**
 * SECURITY NOTE: MVP private-network gate only.
 * Replace with role-based / SSO auth before exposing this panel publicly.
 */
export function LoginPage() {
  const navigate = useNavigate();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (getToken()) return <Navigate to={staffTo("/sessions")} replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(username, password);
      navigate(staffTo("/sessions"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="ncgtc-login">
      <div className="ncgtc-login__orb ncgtc-login__orb--gold" aria-hidden />
      <div className="ncgtc-login__orb ncgtc-login__orb--blue" aria-hidden />
      <div className="ncgtc-login__orb ncgtc-login__orb--teal" aria-hidden />

      <form className="ncgtc-login__card" onSubmit={onSubmit}>
        <div className="ncgtc-login__logo">
          <img src={logoUrl} alt="NCGTC" draggable={false} />
        </div>
        <h1 className="ncgtc-login__title">NCGTC Admin</h1>
        <p className="ncgtc-login__sub">Internal staff access. Not for public end users.</p>

        <label className="ncgtc-login__label" htmlFor="ncgtc-username">
          Username
        </label>
        <input
          id="ncgtc-username"
          className="ncgtc-login__input"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          required
        />

        <label className="ncgtc-login__label" htmlFor="ncgtc-password">
          Password
        </label>
        <input
          id="ncgtc-password"
          className="ncgtc-login__input"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
          required
        />

        {error ? <p className="ncgtc-login__error">{error}</p> : null}

        <button className="ncgtc-login__submit" type="submit" disabled={busy}>
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
