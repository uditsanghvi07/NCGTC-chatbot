import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { formatWhen, listSessions, SessionRow } from "../api";

export function SessionsPage() {
  const [rows, setRows] = useState<SessionRow[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    setError("");
    try {
      const data = await listSessions();
      setRows(data.sessions);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sessions");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  return (
    <section>
      <div className="mb-4 flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-deep">Chat sessions</h1>
          <p className="text-sm text-text-muted">
            IP and location are visible here only — never in the public widget.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="btn-press btn-brand rounded-xl px-3 py-2 text-sm font-bold"
        >
          Refresh
        </button>
      </div>

      {error ? <p className="mb-3 text-sm text-[color:var(--color-error-muted)]">{error}</p> : null}
      {loading ? <p className="text-sm text-text-muted">Loading…</p> : null}

      <div className="glass-panel overflow-x-auto rounded-2xl">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-white/35 text-text-muted">
            <tr>
              <th className="px-3 py-2 font-bold">Session</th>
              <th className="px-3 py-2 font-bold">Name</th>
              <th className="px-3 py-2 font-bold">User</th>
              <th className="px-3 py-2 font-bold">IP</th>
              <th className="px-3 py-2 font-bold">Location</th>
              <th className="px-3 py-2 font-bold">Messages</th>
              <th className="px-3 py-2 font-bold">Started</th>
              <th className="px-3 py-2 font-bold">Last active</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.session_id} className="border-t border-white/40 hover:bg-white/30">
                <td className="px-3 py-2">
                  <Link
                    className="font-bold text-mid hover:text-deep"
                    to={`/sessions/${encodeURIComponent(row.session_id)}`}
                  >
                    {row.session_id.slice(0, 8)}…
                  </Link>
                </td>
                <td className="px-3 py-2">{row.display_name || "—"}</td>
                <td className="px-3 py-2">{row.user_id || "guest"}</td>
                <td className="px-3 py-2">{row.ip_address || "—"}</td>
                <td className="px-3 py-2">{row.location || "—"}</td>
                <td className="px-3 py-2">{row.message_count}</td>
                <td className="px-3 py-2">{formatWhen(row.started_at)}</td>
                <td className="px-3 py-2">{formatWhen(row.last_active_at)}</td>
              </tr>
            ))}
            {!loading && rows.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-3 py-8 text-center text-text-muted">
                  No sessions yet.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </section>
  );
}
