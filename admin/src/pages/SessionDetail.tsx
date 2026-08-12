import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { formatWhen, getSession, MessageRow } from "../api";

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
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Failed to load");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  return (
    <section>
      <Link to="/sessions" className="text-sm font-semibold text-mid hover:text-deep">
        ← Back to sessions
      </Link>
      <h1 className="mt-3 text-xl font-semibold text-deep">Session detail</h1>
      <p className="break-all text-sm text-text-muted">{sessionId}</p>

      {error ? <p className="mt-3 text-sm text-[color:var(--color-error-muted)]">{error}</p> : null}

      {meta ? (
        <dl className="mt-4 grid gap-2 rounded-xl border border-[color:var(--color-border-subtle)] bg-surface p-4 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-text-muted">Name</dt>
            <dd className="font-semibold">{meta.display_name || "—"}</dd>
          </div>
          <div>
            <dt className="text-text-muted">User</dt>
            <dd className="font-semibold">{meta.user_id}</dd>
          </div>
          <div>
            <dt className="text-text-muted">Started</dt>
            <dd className="font-semibold">{formatWhen(meta.started_at)}</dd>
          </div>
          <div>
            <dt className="text-text-muted">IP</dt>
            <dd className="font-semibold">{meta.ip_address || "—"}</dd>
          </div>
          <div>
            <dt className="text-text-muted">Location</dt>
            <dd className="font-semibold">{meta.location || "—"}</dd>
          </div>
        </dl>
      ) : null}

      <div className="mt-6 space-y-3">
        {messages.map((m) => (
          <article
            key={m.id}
            className={`rounded-xl border border-[color:var(--color-border-subtle)] p-3 ${
              m.role === "user" ? "bg-mid/10" : "bg-surface"
            }`}
          >
            <div className="mb-1 flex items-center justify-between gap-2 text-xs text-text-muted">
              <span className="font-semibold uppercase tracking-wide text-deep">{m.role}</span>
              <time>{formatWhen(m.created_at)}</time>
            </div>
            <p className="whitespace-pre-wrap text-sm leading-[1.5] text-text">{m.content}</p>
          </article>
        ))}
        {!error && messages.length === 0 ? (
          <p className="text-sm text-text-muted">No messages in this session.</p>
        ) : null}
      </div>
    </section>
  );
}
