import { ChevronLeft, ChevronRight } from "lucide-react";

export default function OCRPageSelector({
  pages = [],
  activePageIndex = 0,
  onSelectPage,
}) {
  if (!pages || pages.length <= 1) {
    return null;
  }

  const total = pages.length;

  return (
    <div
      role="navigation"
      aria-label="OCR page switcher"
      className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-tm-border bg-tm-sidebar px-3.5 py-2.5"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        {pages.map((page, index) => {
          const isActive = index === activePageIndex;
          return (
            <button
              key={page.ocr_id || page.page_number}
              type="button"
              onClick={() => onSelectPage(index)}
              aria-current={isActive ? "page" : undefined}
              className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                isActive
                  ? "bg-tm-purple text-white"
                  : "border border-tm-border bg-tm-card text-tm-muted hover:text-tm-text"
              }`}
            >
              Page {page.page_number}
            </button>
          );
        })}
      </div>

      <div className="flex items-center gap-1.5 text-xs">
        <button
          type="button"
          disabled={activePageIndex === 0}
          onClick={() => onSelectPage(Math.max(0, activePageIndex - 1))}
          className="inline-flex items-center gap-1 rounded-md border border-tm-border bg-tm-card px-2.5 py-1 font-medium text-tm-text transition hover:bg-tm-elevated disabled:cursor-not-allowed disabled:opacity-45"
        >
          <ChevronLeft aria-hidden="true" className="h-3.5 w-3.5" />
          <span>Prev</span>
        </button>
        <span className="px-1.5 text-tm-muted tabular-nums">
          {activePageIndex + 1} / {total}
        </span>
        <button
          type="button"
          disabled={activePageIndex + 1 >= total}
          onClick={() => onSelectPage(Math.min(total - 1, activePageIndex + 1))}
          className="inline-flex items-center gap-1 rounded-md border border-tm-border bg-tm-card px-2.5 py-1 font-medium text-tm-text transition hover:bg-tm-elevated disabled:cursor-not-allowed disabled:opacity-45"
        >
          <span>Next</span>
          <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
