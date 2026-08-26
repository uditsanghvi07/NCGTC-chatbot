type Props = { status: string };

const STYLES: Record<string, string> = {
  queued: "bg-[color-mix(in_srgb,var(--color-mid)_18%,white)] text-deep",
  processing: "bg-teal/25 text-deep",
  embedded: "admin-status-embedded",
  failed: "bg-[color-mix(in_srgb,var(--color-error-muted)_22%,white)] text-[color:var(--color-error-muted)]",
};

export function StatusBadge({ status }: Props) {
  const key = (status || "").toLowerCase();
  const cls = STYLES[key] || "bg-canvas text-text-muted";
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold uppercase tracking-wide ${cls}`}
    >
      {status || "unknown"}
    </span>
  );
}
