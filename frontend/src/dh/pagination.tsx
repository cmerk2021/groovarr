import "./pagination.css";

const back = "M9.72 3.22a.75.75 0 0 1 1.06 1.06L7.06 8l3.72 3.72a.75.75 0 1 1-1.06 1.06L5.47 8.53a.75.75 0 0 1 0-1.06l4.25-4.25Z";
const on = "M6.28 3.22a.75.75 0 0 0-1.06 1.06L8.94 8l-3.72 3.72a.75.75 0 1 0 1.06 1.06l4.25-4.25a.75.75 0 0 0 0-1.06L6.28 3.22Z";

/** Up to seven slots: first and last page, pages around the current one, and gaps (0). */
function around(page: number, total: number): number[] {
  if (total <= 7) return Array.from({ length: total }, (_, index) => index + 1);
  if (page <= 4) return [1, 2, 3, 4, 5, 0, total];
  if (page >= total - 3) return [1, 0, total - 4, total - 3, total - 2, total - 1, total];
  return [1, 0, page - 1, page, page + 1, 0, total];
}

export function Pagination({
  total,
  page,
  onChange,
  compact = false,
  label = "Pagination",
}: {
  total: number;
  page: number;
  onChange: (page: number) => void;
  compact?: boolean;
  label?: string;
}) {
  const slots = around(page, total);

  const step = (by: number, name: string, path: string) => (
    <button
      type="button"
      className="dh-pages-step"
      aria-label={name}
      disabled={by < 0 ? page === 1 : page === total}
      onClick={() => onChange(page + by)}
    >
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d={path} />
      </svg>
    </button>
  );

  return (
    <nav className="dh-pages" aria-label={label} style={compact ? undefined : ({ "--i": slots.indexOf(page) } as React.CSSProperties)}>
      {step(-1, "Previous page", back)}
      {compact ? (
        <p className="dh-pages-count" aria-live="polite">
          <b>{page}</b> of {total}
        </p>
      ) : (
        <div className="dh-pages-list">
          <i className="dh-pages-mark" aria-hidden="true" />
          {slots.map((number, index) =>
            number ? (
              <button type="button" key={index} aria-label={"Page " + number} aria-current={number === page ? "page" : undefined} onClick={() => onChange(number)}>
                {number}
              </button>
            ) : (
              <button type="button" key={index} disabled aria-hidden="true">
                …
              </button>
            ),
          )}
        </div>
      )}
      {step(1, "Next page", on)}
    </nav>
  );
}
