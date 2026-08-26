const PAGE_SIZE = 10;

export function pageCountFor(total: number, size = PAGE_SIZE): number {
  return Math.max(1, Math.ceil(Math.max(0, total) / size));
}

export function slicePage<T>(rows: T[], page: number, size = PAGE_SIZE): T[] {
  const start = (Math.max(1, page) - 1) * size;
  return rows.slice(start, start + size);
}

function pageItems(current: number, pageCount: number): Array<number | "ellipsis"> {
  if (pageCount <= 7) {
    return Array.from({ length: pageCount }, (_, i) => i + 1);
  }
  const items: Array<number | "ellipsis"> = [1];
  const left = Math.max(2, current - 1);
  const right = Math.min(pageCount - 1, current + 1);
  if (left > 2) items.push("ellipsis");
  for (let n = left; n <= right; n += 1) items.push(n);
  if (right < pageCount - 1) items.push("ellipsis");
  items.push(pageCount);
  return items;
}

export function PaginationBar({
  page,
  total,
  pageSize = PAGE_SIZE,
  onPage,
}: {
  page: number;
  total: number;
  pageSize?: number;
  onPage: (page: number) => void;
}) {
  if (total <= 0) return null;
  const pageCount = pageCountFor(total, pageSize);
  const current = Math.min(Math.max(1, page), pageCount);
  const start = (current - 1) * pageSize + 1;
  const end = Math.min(total, current * pageSize);
  const items = pageItems(current, pageCount);

  return (
    <div className="admin-page">
      <p className="admin-page__count">
        Showing {start}–{end} of {total}
      </p>
      <nav className="admin-pager" aria-label="Pagination">
        <button
          type="button"
          className="admin-pager__btn"
          disabled={current <= 1}
          onClick={() => onPage(current - 1)}
        >
          Previous
        </button>
        {items.map((item, i) =>
          item === "ellipsis" ? (
            <span key={`e-${i}`} className="admin-pager__ellipsis">
              …
            </span>
          ) : (
            <button
              key={item}
              type="button"
              className={`admin-pager__btn${item === current ? " is-current" : ""}`}
              onClick={() => onPage(item)}
              aria-current={item === current ? "page" : undefined}
            >
              {item}
            </button>
          ),
        )}
        <button
          type="button"
          className="admin-pager__btn"
          disabled={current >= pageCount}
          onClick={() => onPage(current + 1)}
        >
          Next
        </button>
      </nav>
    </div>
  );
}

export { PAGE_SIZE };
