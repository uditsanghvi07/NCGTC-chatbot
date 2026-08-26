import { ChangeEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  deleteDocument,
  DocumentRow,
  formatBytes,
  formatWhen,
  listDocuments,
  previewDocument,
  uploadDocument,
} from "../api";
import { StatusBadge } from "../components/StatusBadge";

const ACTIVE = new Set(["queued", "processing"]);

export function DocumentsPage() {
  const [rows, setRows] = useState<DocumentRow[]>([]);
  const [error, setError] = useState("");
  const [busyUpload, setBusyUpload] = useState(false);
  const [preview, setPreview] = useState<{ filename: string; text: string; truncated: boolean } | null>(
    null,
  );
  const [pendingDelete, setPendingDelete] = useState<DocumentRow | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState("");
  const [highlightId, setHighlightId] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const needsPoll = useMemo(
    () => rows.some((r) => ACTIVE.has((r.status || "").toLowerCase())),
    [rows],
  );

  const load = useCallback(async () => {
    try {
      const data = await listDocuments();
      setRows(data.documents);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load documents");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!needsPoll) return;
    const id = window.setInterval(() => {
      void load();
    }, 5000);
    return () => window.clearInterval(id);
  }, [needsPoll, load]);

  async function onUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusyUpload(true);
    setError("");
    try {
      const res = await uploadDocument(file);
      setHighlightId(res.doc_id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusyUpload(false);
    }
  }

  async function confirmDelete() {
    const doc = pendingDelete;
    if (!doc) return;
    setDeletingId(doc.doc_id);
    setError("");
    setSuccessMsg("");
    try {
      const result = await deleteDocument(doc.doc_id);
      setRows((prev) => prev.filter((r) => r.doc_id !== doc.doc_id));
      setPendingDelete(null);
      setSuccessMsg(
        `"${result.filename || doc.filename}" deleted (file, vectors, and database row removed).`,
      );
      window.setTimeout(() => setSuccessMsg(""), 5000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed");
    } finally {
      setDeletingId(null);
    }
  }

  async function onPreview(doc: DocumentRow) {
    try {
      const data = await previewDocument(doc.doc_id);
      setPreview({
        filename: data.filename,
        text: data.preview,
        truncated: data.truncated,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Preview failed");
    }
  }

  return (
    <section>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-deep">Documents</h1>
          <p className="text-sm text-text-muted">
            Metadata and status only. Extracted text is available on demand.
          </p>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-lg bg-mid px-3 py-2 text-sm font-semibold text-white hover:bg-deep"
          >
            Refresh
          </button>
          <button
            type="button"
            disabled={busyUpload}
            onClick={() => fileRef.current?.click()}
            className="rounded-lg bg-deep px-3 py-2 text-sm font-semibold text-white hover:bg-mid disabled:opacity-40"
          >
            {busyUpload ? "Uploading…" : "Upload"}
          </button>
          <input
            ref={fileRef}
            type="file"
            className="hidden"
            accept=".pdf,.csv,.ppt,.pptx,.docx,.txt"
            onChange={onUpload}
          />
        </div>
      </div>

      {needsPoll ? (
        <p className="mb-3 text-sm text-text-muted">
          Processing in progress — refreshing every 5 seconds.
        </p>
      ) : null}
      {error ? <p className="mb-3 text-sm text-[color:var(--color-error-muted)]">{error}</p> : null}
      {successMsg ? (
        <p className="mb-3 text-sm font-medium text-[color:var(--color-success,#0d7a5f)]">{successMsg}</p>
      ) : null}

      <div className="overflow-x-auto rounded-xl border border-[color:var(--color-border-subtle)] bg-surface">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-canvas text-text-muted">
            <tr>
              <th className="px-3 py-2 font-semibold">Filename</th>
              <th className="px-3 py-2 font-semibold">Type</th>
              <th className="px-3 py-2 font-semibold">Size</th>
              <th className="px-3 py-2 font-semibold">Status</th>
              <th className="px-3 py-2 font-semibold">Uploaded by</th>
              <th className="px-3 py-2 font-semibold">Uploaded at</th>
              <th className="px-3 py-2 font-semibold">Actions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr
                key={row.doc_id}
                className={`border-t border-[color:var(--color-border-subtle)] ${
                  highlightId === row.doc_id ? "bg-cream/50" : "hover:bg-canvas"
                }`}
              >
                <td className="px-3 py-2 font-semibold text-text">{row.filename}</td>
                <td className="px-3 py-2 uppercase">{row.file_type}</td>
                <td className="px-3 py-2">{formatBytes(row.size_bytes)}</td>
                <td className="px-3 py-2">
                  <StatusBadge status={row.status} />
                  {row.status === "failed" && row.error_message ? (
                    <p className="mt-1 max-w-xs text-xs text-[color:var(--color-error-muted)]">
                      {row.error_message}
                    </p>
                  ) : null}
                </td>
                <td className="px-3 py-2">{row.uploaded_by || "—"}</td>
                <td className="px-3 py-2">{formatWhen(row.uploaded_at)}</td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      className="text-sm font-semibold text-mid hover:text-deep"
                      onClick={() => void onPreview(row)}
                    >
                      View extracted text preview
                    </button>
                    <button
                      type="button"
                      disabled={deletingId === row.doc_id}
                      className="text-sm font-semibold text-[color:var(--color-error-muted)] hover:underline disabled:opacity-40"
                      onClick={() => setPendingDelete(row)}
                    >
                      {deletingId === row.doc_id ? "Deleting…" : "Delete"}
                    </button>
                  </div>
                </td>
              </tr>
            ))}
            {rows.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-3 py-8 text-center text-text-muted">
                  No documents uploaded yet.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>

      {pendingDelete ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[color-mix(in_srgb,var(--color-text)_45%,transparent)] p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="w-full max-w-md rounded-xl bg-surface p-5 shadow-[var(--shadow-panel)]">
            <h2 className="text-lg font-semibold text-deep">Delete document?</h2>
            <p className="mt-2 text-sm text-text-muted">
              Permanently delete <span className="font-semibold text-text">{pendingDelete.filename}</span>?
              This removes the file from disk, all vector embeddings, and the database row. This cannot be undone.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                disabled={deletingId !== null}
                className="rounded-lg px-3 py-2 text-sm font-semibold text-mid hover:bg-canvas disabled:opacity-40"
                onClick={() => setPendingDelete(null)}
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deletingId !== null}
                className="rounded-lg bg-[color:var(--color-error-muted,#b42318)] px-3 py-2 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-40"
                onClick={() => void confirmDelete()}
              >
                {deletingId ? "Deleting…" : "Delete permanently"}
              </button>
            </div>
          </div>
        </div>
      ) : null}

      {preview ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[color-mix(in_srgb,var(--color-text)_45%,transparent)] p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="max-h-[80vh] w-full max-w-xl overflow-auto rounded-xl bg-surface p-5 shadow-[var(--shadow-panel)]">
            <div className="mb-3 flex items-start justify-between gap-3">
              <div>
                <h2 className="font-semibold text-deep">Extracted text preview</h2>
                <p className="text-sm text-text-muted">{preview.filename}</p>
              </div>
              <button
                type="button"
                className="rounded-md px-2 py-1 text-sm font-semibold text-mid hover:bg-canvas"
                onClick={() => setPreview(null)}
              >
                Close
              </button>
            </div>
            <pre className="whitespace-pre-wrap rounded-lg bg-canvas p-3 text-sm leading-[1.5] text-text">
              {preview.text || "(empty)"}
            </pre>
            {preview.truncated ? (
              <p className="mt-2 text-xs text-text-muted">Showing first ~500 characters only.</p>
            ) : null}
          </div>
        </div>
      ) : null}
    </section>
  );
}
