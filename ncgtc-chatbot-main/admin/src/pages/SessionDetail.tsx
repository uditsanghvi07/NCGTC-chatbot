import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { formatWhen, getSession, MessageRow } from "../api";
import { PAGE_SIZE, PaginationBar, pageCountFor, slicePage } from "../components/Pagination";
import { SearchBar, haystackMatch } from "../components/SearchBar";
import { staffTo } from "../staffPath";

export function SessionDetailPage() {
  const { sessionId = "" } = useParams();
  const [meta, setMeta] = useState<{
    user_id: string;
    display_name: string;
    ip_address: string;
    location: string;
    started_at: string;
  } | null>(null);
  const [messages, setMessages] = useState<MessageRow[]>([]);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await getSession(sessionId);
        if (cancelled) return;
        setMeta({
          user_id: data.session.user_id,
          display_name: data.session.display_name || "",
          ip_address: data.session.ip_address,
          location: data.session.location,
          started_at: data.session.started_at,
        });
        setMessages(data.messages);
        setQuery("");
        setPage(1);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const filtered = useMemo(
    () =>
      messages.filter((m) =>
        haystackMatch([m.role, m.content, m.created_at, formatWhen(m.created_at)], query),
      ),
    [messages, query],
  );
  const current = Math.min(page, pageCountFor(filtered.length));
  const pageMessages = useMemo(() => slicePage(filtered, current), [filtered, current]);

  return (
    <section className="admin-detail">
      <Link to={staffTo("/sessions")} className="admin-detail__back">
        ← Back to sessions
      </Link>

      <div className="admin-page-head">
        <div className="admin-page-head__copy min-w-0">
          <h1>Session detail</h1>
          <p className="break-all">{sessionId}</p>
        </div>
        {meta ? (
          <div className="admin-toolbar">
            <SearchBar
              key={sessionId}
              placeholder="Search messages by word or date..."
              onSearch={(q) => {
                setQuery(q);
                setPage(1);
              }}
            />
          </div>
        ) : null}
      </div>

      {error ? <p className="mt-2 text-sm text-[color:var(--color-error-muted)]">{error}</p> : null}

      {meta ? (
        <div className="admin-meta">
          <div>
            <span>Name</span>
            <strong>{meta.display_name || "—"}</strong>
          </div>
          <div>
            <span>User</span>
            <strong>{meta.user_id || "guest"}</strong>
          </div>
          <div>
            <span>Started</span>
            <strong>{formatWhen(meta.started_at)}</strong>
          </div>
          <div>
            <span>IP</span>
            <strong>{meta.ip_address || "—"}</strong>
          </div>
          <div className="admin-meta__wide">
            <span>Location</span>
            <strong>{meta.location || "—"}</strong>
          </div>
        </div>
      ) : null}

      <div className="admin-thread">
        {pageMessages.map((m) => (
          <article
            key={m.id}
            className={`admin-bubble admin-bubble--${m.role === "user" ? "user" : "assistant"}`}
          >
            <header>
              <span>{m.role}</span>
              <time>{formatWhen(m.created_at)}</time>
            </header>
            <p>{linkify(m.content)}</p>
          </article>
        ))}
        {!error && messages.length === 0 ? (
          <p className="text-sm text-text-muted">No messages in this session.</p>
        ) : null}
        {!error && messages.length > 0 && filtered.length === 0 ? (
          <p className="text-sm text-text-muted">No messages match that search.</p>
        ) : null}
      </div>
      <PaginationBar page={current} total={filtered.length} pageSize={PAGE_SIZE} onPage={setPage} />
    </section>
  );
}

function linkify(text: string) {
  const parts = text.split(/(https?:\/\/[^\s<>"']+)/gi);
  return parts.map((part, i) => {
    if (!/^https?:\/\//i.test(part)) return <span key={i}>{part}</span>;
    const trailing = part.match(/[),.;]+$/)?.[0] ?? "";
    const href = trailing ? part.slice(0, -trailing.length) : part;
    return (
      <span key={i}>
        <a href={href} target="_blank" rel="noopener noreferrer">
          {href}
        </a>
        {trailing}
      </span>
    );
  });
}
