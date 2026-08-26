import { ChangeEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  deleteDocument,
  DocumentRow,
  formatBytes,
  formatWhen,
  listDocuments,
  openDocumentFile,
  uploadDocument,
} from "../api";
import { PAGE_SIZE, PaginationBar, pageCountFor, slicePage } from "../components/Pagination";
import { SearchBar, haystackMatch } from "../components/SearchBar";
import { StatusBadge } from "../components/StatusBadge";

const ACTIVE = new Set(["queued", "processing"]);

export function DocumentsPage() {
  const [rows, setRows] = useState<DocumentRow[]>([]);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const [busyUpload, setBusyUpload] = useState(false);
  const [openingId, setOpeningId] = useState<string | null>(null);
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
      setPage(1);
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
      setRows((prev) => {
        const next = prev.filter((r) => r.doc_id !== doc.doc_id);
        const shown = next.filter((r) =>
          haystackMatch(
            [
              r.filename,
              r.file_type,
              r.status,
              r.uploaded_by,
              r.uploaded_at,
              r.doc_id,
              formatWhen(r.uploaded_at),
            ],
            query,
          ),
        );
        setPage((p) => Math.min(p, pageCountFor(shown.length)));
        return next;
      });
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

  const filtered = useMemo(
    () =>
      rows.filter((row) =>
        haystackMatch(
          [
            row.filename,
            row.file_type,
            row.status,
            row.error_message,
            row.uploaded_by,
            row.uploaded_at,
            row.doc_id,
            formatBytes(row.size_bytes),
            formatWhen(row.uploaded_at),
          ],
          query,
        ),
      ),
    [rows, query],
  );
  const pageCount = pageCountFor(filtered.length);
  const current = Math.min(page, pageCount);
  const pageRows = useMemo(() => slicePage(filtered, current), [filtered, current]);

  async function onOpenFile(doc: DocumentRow) {
    setOpeningId(doc.doc_id);
    setError("");
    try {
      await openDocumentFile(doc);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not open the document");
    } finally {
      setOpeningId(null);
    }
  }

  return (
    <section className="admin-list">
      <div className="admin-page-head">
        <div className="admin-page-head__copy">
          <h1>Documents</h1>
          <p>
            Admin uploads are shared with every chat session. Open a file in a new tab (PDF) or
            download it (CSV / Excel / Word).
          </p>
        </div>
        <div className="admin-toolbar">
          <SearchBar
            placeholder="Search filename, status."
            onSearch={(q) => {
              setQuery(q);
              setPage(1);
            }}
          />
          <button type="button" onClick={() => void load()} className="admin-action">
            Refresh
          </button>
          <button
            type="button"
            disabled={busyUpload}
            onClick={() => fileRef.current?.click()}
            className="admin-action-deep disabled:opacity-40"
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

      <div className="glass-panel admin-table-card rounded-2xl">
        <div className="admin-table-wrap">
          <table className="admin-table">
            <thead>
              <tr>
                <th>Filename</th>
                <th>Type</th>
                <th>Size</th>
                <th>Status</th>
                <th>Uploaded by</th>
                <th>Uploaded at</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {pageRows.map((row) => (
                <tr key={row.doc_id} className={highlightId === row.doc_id ? "bg-cream/50" : undefined}>
                  <td className="font-semibold text-text">{row.filename}</td>
                  <td className="uppercase">{row.file_type}</td>
                  <td>{formatBytes(row.size_bytes)}</td>
                  <td>
                    <StatusBadge status={row.status} />
                    {row.status === "failed" && row.error_message ? (
                      <p className="mt-1 max-w-xs text-xs text-[color:var(--color-error-muted)]">
                        {row.error_message}
                      </p>
                    ) : null}
                  </td>
                  <td>{row.uploaded_by || "—"}</td>
                  <td>{formatWhen(row.uploaded_at)}</td>
                  <td>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={openingId === row.doc_id}
                        className="text-sm font-semibold text-mid hover:text-deep disabled:opacity-40"
                        onClick={() => void onOpenFile(row)}
                      >
                        {openingId === row.doc_id ? "Opening…" : "Open document"}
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
                <td colSpan={7} className="admin-table__empty">
                  No documents uploaded yet.
                </td>
              </tr>
            ) : null}
            {rows.length > 0 && filtered.length === 0 ? (
              <tr>
                <td colSpan={7} className="admin-table__empty">
                  No documents match that search.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
        </div>
        <PaginationBar page={current} total={filtered.length} pageSize={PAGE_SIZE} onPage={setPage} />
      </div>

      {pendingDelete ? (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[color-mix(in_srgb,var(--color-text)_45%,transparent)] p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="glass-panel w-full max-w-md rounded-2xl p-5">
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
    </section>
  );
}
