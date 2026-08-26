import { FormEvent, useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";
import { getToken, login } from "../api";
import logoUrl from "../assets/ncgtc-logo.png";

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

  if (getToken()) return <Navigate to="/sessions" replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(username, password);
      navigate("/sessions");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden px-4">
      <div className="pointer-events-none absolute inset-0 flex items-center justify-center" aria-hidden>
        <img
          src={logoUrl}
          alt=""
          className="h-[75vmin] w-[75vmin] object-contain opacity-25 blur-[28px] saturate-125"
          draggable={false}
        />
      </div>
      <form onSubmit={onSubmit} className="glass-panel relative z-10 w-full max-w-sm rounded-2xl p-6">
        <div className="mx-auto mb-4 flex h-16 w-16 items-center justify-center rounded-2xl bg-white/70 p-2 ring-1 ring-white/80">
          <img src={logoUrl} alt="NCGTC" className="h-full w-full object-contain" />
        </div>
        <h1 className="text-center text-xl font-bold text-deep">NCGTC Admin</h1>
        <p className="mt-1 text-center text-sm text-text-muted">
          Internal staff access. Not for public end users.
        </p>
        <label className="mt-5 block text-sm font-bold text-text">
          Username
          <input
            className="mt-1 w-full rounded-xl border border-white/50 bg-white/55 px-3 py-2 outline-none focus:ring-2 focus:ring-[color:var(--color-accent)]"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            required
          />
        </label>
        <label className="mt-3 block text-sm font-bold text-text">
          Password
          <input
            type="password"
            className="mt-1 w-full rounded-xl border border-white/50 bg-white/55 px-3 py-2 outline-none focus:ring-2 focus:ring-[color:var(--color-accent)]"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            required
          />
        </label>
        {error ? (
          <p className="mt-3 text-sm text-[color:var(--color-error-muted)]">{error}</p>
        ) : null}
        <button
          type="submit"
          disabled={busy}
          className="btn-press btn-brand mt-5 w-full rounded-xl px-4 py-2.5 font-bold disabled:opacity-40"
        >
          {busy ? "Signing in…" : "Sign in"}
        </button>
      </form>
    </div>
  );
}
