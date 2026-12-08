import { useState } from "react";
import { ChevronRight, Filter, ShieldCheck } from "lucide-react";

const SEVERITY_STYLES = {
  high: "border-rose-500/45 bg-rose-500/15 text-rose-200",
  medium: "border-amber-500/45 bg-amber-500/15 text-amber-200",
  low: "border-sky-500/45 bg-sky-500/15 text-sky-200",
  info: "border-tm-border bg-tm-elevated text-tm-muted",
};

const CATEGORY_LABELS = {
  all: "All Categories",
  metadata: "Metadata",
  font: "Font",
  layout: "Layout",
  hidden_content: "Hidden Content",
  revision: "Revision",
  signature: "Signature",
  ocr_comparison: "OCR Comparison",
};

export default function EvidenceList({
  evidence = [],
  categoryLabels = CATEGORY_LABELS,
  emptyMessage = "No technical anomalies or observations were triggered for this document.",
}) {
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [severityFilter, setSeverityFilter] = useState("all");

  const filtered = evidence.filter((item) => {
    const catOk =
      categoryFilter === "all" || item.category === categoryFilter;
    const sevOk =
      severityFilter === "all" || item.severity === severityFilter;
    return catOk && sevOk;
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 rounded-xl border border-tm-border bg-tm-bg/70 p-3 text-xs">
        <div className="flex items-center gap-2 font-medium text-tm-text">
          <Filter
            aria-hidden="true"
            className="h-3.5 w-3.5 text-tm-purple-light"
          />
          <span>
            Showing {filtered.length} of {evidence.length} structured evidence
            item(s)
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex items-center gap-1.5 text-tm-muted">
            <span>Category:</span>
            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="rounded-lg border border-tm-border bg-tm-sidebar px-2.5 py-1 text-xs text-tm-text focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
            >
              {Object.entries(categoryLabels).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>

          <label className="inline-flex items-center gap-1.5 text-tm-muted">
            <span>Severity:</span>
            <select
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="rounded-lg border border-tm-border bg-tm-sidebar px-2.5 py-1 text-xs text-tm-text focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
            >
              <option value="all">All Severities</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
              <option value="info">Info</option>
            </select>
          </label>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-tm-border bg-tm-sidebar px-4 py-8 text-center text-xs text-tm-muted">
          <ShieldCheck
            aria-hidden="true"
            className="h-6 w-6 text-emerald-400"
          />
          <p className="font-medium text-tm-text">
            {evidence.length === 0
              ? emptyMessage
              : "No evidence items match the active category/severity filter."}
          </p>
        </div>
      ) : (
        <div
          aria-label="Forensic evidence items"
          className="space-y-2.5"
        >
          {filtered.map((ev, idx) => {
            const sevBadge =
              SEVERITY_STYLES[ev.severity] || SEVERITY_STYLES.info;
            const locText = ev.page_number
              ? `Page ${ev.page_number}${
                  ev.location
                    ? ` · bbox (${ev.location.x0}, ${ev.location.y0}, ${ev.location.x1}, ${ev.location.y1})`
                    : ""
                }`
              : ev.region
              ? `${ev.content_location || "Region"} · box (${ev.region.x0}, ${ev.region.y0}, ${ev.region.x1}, ${ev.region.y1})`
              : ev.content_location || "Document-level";

            return (
              <details
                key={ev.evidence_id}
                open={idx < 3 || ev.severity === "high"}
                className="group rounded-xl border border-tm-border bg-tm-sidebar text-xs"
              >
                <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 px-4 py-3 select-none hover:bg-tm-elevated/60 rounded-xl">
                  <div className="flex items-center gap-2.5 min-w-0">
                    <ChevronRight
                      aria-hidden="true"
                      className="h-4 w-4 shrink-0 text-tm-muted transition-transform group-open:rotate-90"
                    />
                    <span
                      className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${sevBadge}`}
                    >
                      {ev.severity}
                    </span>
                    <span className="shrink-0 rounded-md border border-tm-border bg-tm-bg/70 px-2 py-0.5 font-mono text-[10px] text-tm-purple-light">
                      {categoryLabels[ev.category] || ev.category}
                    </span>
                    <span className="font-semibold text-tm-text break-words">
                      {ev.title}
                    </span>
                  </div>
                  <span className="font-mono text-[11px] text-tm-muted">
                    {locText}
                  </span>
                </summary>

                <div className="border-t border-tm-border px-4 py-3.5 space-y-3 bg-tm-bg/40 rounded-b-xl">
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-tm-muted">
                      Observed Fact
                    </p>
                    <p className="mt-0.5 text-tm-text leading-relaxed">
                      {ev.description}
                    </p>
                    <p className="mt-1.5 rounded-lg border border-tm-border bg-tm-sidebar px-3 py-2 font-mono text-[11px] text-tm-purple-light break-words">
                      {ev.observed_value}
                    </p>
                  </div>

                  <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                    <div className="rounded-lg border border-tm-border bg-tm-sidebar p-3">
                      <p className="text-[11px] font-semibold text-tm-muted">
                        Expected Context (Comparison)
                      </p>
                      <p className="mt-1 leading-relaxed text-tm-text">
                        {ev.expected_context}
                      </p>
                    </div>
                    <div className="rounded-lg border border-tm-border bg-tm-sidebar p-3">
                      <p className="text-[11px] font-semibold text-tm-purple-light">
                        Why This May Matter (Interpretation)
                      </p>
                      <p className="mt-1 leading-relaxed text-tm-text">
                        {ev.reasoning}
                      </p>
                    </div>
                    <div className="rounded-lg border border-amber-500/25 bg-amber-500/5 p-3">
                      <p className="text-[11px] font-semibold text-amber-200">
                        Limitations (What This Cannot Prove)
                      </p>
                      <p className="mt-1 leading-relaxed text-tm-muted">
                        {ev.limitations}
                      </p>
                    </div>
                  </div>
                </div>
              </details>
            );
          })}
        </div>
      )}
    </div>
  );
}
