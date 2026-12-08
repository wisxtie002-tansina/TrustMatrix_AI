import { Type } from "lucide-react";

export default function FontAnalysisViewer({ fontSummary, fontEvidence = [] }) {
  if (!fontSummary) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No font analysis data available for this run.
      </div>
    );
  }

  const inventory = fontSummary.font_inventory || [];
  const sizes = fontSummary.unique_font_sizes || [];

  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
          <dt className="text-tm-muted">Spans / Runs Inspected</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-tm-text">
            {(fontSummary.total_spans_inspected || 0).toLocaleString()}
          </dd>
        </div>
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
          <dt className="text-tm-muted">Distinct Font Families</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-tm-text">
            {fontSummary.unique_font_family_count ?? 0} (
            {fontSummary.unique_font_count ?? 0} raw variants)
          </dd>
        </div>
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
          <dt className="text-tm-muted">Dominant Font Family</dt>
          <dd className="mt-1 font-medium text-tm-purple-light break-words">
            {fontSummary.dominant_font_family || "None detected"}
          </dd>
        </div>
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
          <dt className="text-tm-muted">Dominant Font Size</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-tm-text">
            {fontSummary.dominant_font_size
              ? `${fontSummary.dominant_font_size} pt`
              : "—"}
          </dd>
        </div>
      </dl>

      {sizes.length > 0 && (
        <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3.5 text-xs">
          <p className="font-semibold text-tm-text">
            Observed Point Sizes Across Document ({sizes.length})
          </p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {sizes.map((sz) => (
              <span
                key={sz}
                className={`rounded-md border px-2 py-0.5 font-mono text-[11px] ${
                  sz < 4
                    ? "border-amber-500/40 bg-amber-500/10 text-amber-200"
                    : "border-tm-border bg-tm-elevated text-tm-text"
                }`}
              >
                {sz} pt
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-xl border border-tm-border bg-tm-sidebar overflow-hidden">
        <div className="flex items-center gap-2 border-b border-tm-border bg-tm-card px-4 py-2.5 text-xs font-semibold text-tm-text">
          <Type aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
          <span>Font Inventory ({inventory.length})</span>
        </div>

        {inventory.length === 0 ? (
          <p className="p-4 text-xs text-tm-muted">
            No embedded native text spans or runs were found (e.g., image-only scanned PDF).
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-tm-border bg-tm-bg/70 text-tm-muted">
                <tr>
                  <th className="px-4 py-2.5 font-medium">Raw Font Name</th>
                  <th className="px-4 py-2.5 font-medium">Normalized Family</th>
                  <th className="px-4 py-2.5 font-medium">Characters</th>
                  <th className="px-4 py-2.5 font-medium">Pages</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-tm-border/60">
                {inventory.map((item) => (
                  <tr key={item.font_name}>
                    <td className="px-4 py-2 font-mono text-tm-text">
                      {item.font_name}
                    </td>
                    <td className="px-4 py-2 text-tm-purple-light font-medium">
                      {item.font_family}
                    </td>
                    <td className="px-4 py-2 font-mono text-tm-text">
                      {(item.char_count || 0).toLocaleString()}
                    </td>
                    <td className="px-4 py-2 font-mono text-tm-muted">
                      {item.pages && item.pages.length > 0
                        ? item.pages.join(", ")
                        : "Flow (DOCX)"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {fontEvidence.length > 0 && (
        <div className="rounded-xl border border-tm-border bg-tm-bg/60 p-3.5 space-y-2">
          <p className="text-xs font-semibold text-tm-text">
            Font Consistency Findings ({fontEvidence.length})
          </p>
          <ul className="space-y-2 text-xs">
            {fontEvidence.map((ev) => (
              <li
                key={ev.evidence_id}
                className="rounded-lg border border-tm-border bg-tm-sidebar p-3 space-y-1"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-tm-text">{ev.title}</span>
                  <span className="font-mono text-[11px] text-tm-purple-light">
                    {ev.page_number
                      ? `Page ${ev.page_number}`
                      : ev.content_location || "Document"}
                    {ev.location
                      ? ` · bbox (${ev.location.x0}, ${ev.location.y0}, ${ev.location.x1}, ${ev.location.y1})`
                      : ""}
                  </span>
                </div>
                <p className="text-tm-muted">{ev.description}</p>
                <p className="font-mono text-[11px] text-tm-text break-words">
                  Observed: {ev.observed_value}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
