import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { formatWhen, listSessions, SessionRow } from "../api";
import { PAGE_SIZE, PaginationBar, pageCountFor, slicePage } from "../components/Pagination";
import { SearchBar, haystackMatch } from "../components/SearchBar";
import { staffTo } from "../staffPath";

export function SessionsPage() {
  const [rows, setRows] = useState<SessionRow[]>([]);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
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

  const filtered = useMemo(
    () =>
      rows.filter((row) =>
        haystackMatch(
          [
            row.session_id,
            row.display_name,
            row.user_id,
            row.ip_address,
            row.location,
            row.message_count,
            row.started_at,
            row.last_active_at,
            formatWhen(row.started_at),
            formatWhen(row.last_active_at),
          ],
          query,
        ),
      ),
    [rows, query],
  );
  const pageCount = pageCountFor(filtered.length);
  const current = Math.min(page, pageCount);
  const pageRows = useMemo(() => slicePage(filtered, current), [filtered, current]);

  return (
    <section className="admin-list">
      <div className="admin-page-head">
        <div className="admin-page-head__copy">
          <h1>Chat sessions</h1>
          <p>IP and location are visible here only — never in the public widget.</p>
        </div>
        <div className="admin-toolbar">
          <SearchBar
            placeholder="Search name, session, ID."
            onSearch={(q) => {
              setQuery(q);
              setPage(1);
            }}
          />
          <button type="button" onClick={() => void load()} className="admin-action-deep">
            Refresh
          </button>
        </div>
      </div>

      {error ? <p className="mb-3 text-sm text-[color:var(--color-error-muted)]">{error}</p> : null}
      {loading ? <p className="text-sm text-text-muted">Loading…</p> : null}

      <div className="glass-panel admin-table-card rounded-2xl">
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead>
              <tr>
                <th>Session</th>
                <th>Name</th>
                <th>User</th>
                <th>IP</th>
                <th>Location</th>
                <th>Messages</th>
                <th>Started</th>
                <th>Last active</th>
              </tr>
            </thead>
            <tbody>
              {pageRows.map((row) => (
                <tr key={row.session_id}>
                  <td>
                    <Link
                      className="font-bold text-mid hover:text-deep"
                      to={staffTo(`/sessions/${encodeURIComponent(row.session_id)}`)}
                    >
                      {row.session_id.slice(0, 8)}…
                    </Link>
                  </td>
                  <td>{row.display_name || "—"}</td>
                  <td>{row.user_id || "guest"}</td>
                  <td>{row.ip_address || "—"}</td>
                  <td>{row.location || "—"}</td>
                  <td>{row.message_count}</td>
                  <td>{formatWhen(row.started_at)}</td>
                  <td>{formatWhen(row.last_active_at)}</td>
                </tr>
              ))}
              {!loading && rows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="admin-table__empty">
                    No sessions yet.
                  </td>
                </tr>
              ) : null}
              {!loading && rows.length > 0 && filtered.length === 0 ? (
                <tr>
                  <td colSpan={8} className="admin-table__empty">
                    No sessions match that search.
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <PaginationBar page={current} total={filtered.length} pageSize={PAGE_SIZE} onPage={setPage} />
      </div>
    </section>
  );
}
