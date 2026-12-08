import { useState } from "react";
import { Layers } from "lucide-react";

const SEVERITY_DOT = {
  high: "bg-rose-400 text-rose-200 border-rose-500/40",
  medium: "bg-amber-400 text-amber-200 border-amber-500/40",
  low: "bg-sky-400 text-sky-200 border-sky-500/40",
  info: "bg-tm-muted text-tm-muted border-tm-border",
};

export default function PageForensicsViewer({ pageAnalyses = [] }) {
  const [selectedIndex, setSelectedIndex] = useState(0);

  if (!pageAnalyses || pageAnalyses.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No page-level forensic records available for this run.
      </div>
    );
  }

  const safeIdx = Math.min(selectedIndex, pageAnalyses.length - 1);
  const current = pageAnalyses[safeIdx];
  const isPdf = current.document_type === "pdf";
  const layout = current.layout || {};
  const fonts = current.fonts || {};
  const hidden = current.hidden_content || {};
  const findings = current.findings_preview || [];

  return (
    <div className="space-y-4">
      {pageAnalyses.length > 1 && (
        <div
          role="group"
          aria-label="Select page for forensic breakdown"
          className="flex items-center gap-2 overflow-x-auto pb-1"
        >
          {pageAnalyses.map((pg, idx) => {
            const active = idx === safeIdx;
            return (
              <button
                key={pg.page_number ?? idx}
                type="button"
                onClick={() => setSelectedIndex(idx)}
                className={`flex-none rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? "border-tm-purple bg-tm-purple/20 text-tm-text"
                    : "border-tm-border bg-tm-bg/70 text-tm-muted hover:text-tm-text"
                }`}
              >
                <span>{pg.unit_label}</span>
                {pg.finding_count > 0 && (
                  <span className="ml-1.5 rounded-full bg-tm-elevated px-1.5 py-0.5 font-mono text-[10px] text-tm-purple-light">
                    {pg.finding_count}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}

      <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-tm-border pb-3">
          <div className="flex items-center gap-2 font-semibold text-tm-text">
            <Layers
              aria-hidden="true"
              className="h-4 w-4 text-tm-purple-light"
            />
            <span>{current.unit_label}</span>
          </div>
          <span className="font-mono text-tm-muted">
            {current.finding_count} finding(s) linked to this unit
          </span>
        </div>

        {isPdf ? (
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">Dimensions (pt)</dt>
              <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                {layout.width_pt} × {layout.height_pt}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">Rotation</dt>
              <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                {layout.rotation_degrees ?? 0}°
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">Dominant Font</dt>
              <dd className="mt-0.5 font-medium text-tm-purple-light truncate">
                {fonts.dominant_body_font || "None"}
                {fonts.dominant_body_size
                  ? ` (${fonts.dominant_body_size}pt)`
                  : ""}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">Visible / Inv Spans</dt>
              <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                {layout.visible_span_count ?? 0} /{" "}
                {hidden.invisible_span_count ?? 0}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">Embedded Images</dt>
              <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                {layout.embedded_image_count ?? 0}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">Annotations / Forms</dt>
              <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                {hidden.annotation_count ?? 0} / {hidden.form_field_count ?? 0}
              </dd>
            </div>
          </dl>
        ) : (
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">Paragraphs / Tables</dt>
              <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                {layout.paragraph_count ?? 0} / {layout.table_count ?? 0}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">Dominant Font</dt>
              <dd className="mt-0.5 font-medium text-tm-purple-light truncate">
                {fonts.dominant_body_font || "Default"}
                {fonts.dominant_body_size
                  ? ` (${fonts.dominant_body_size}pt)`
                  : ""}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">
                Tracked Changes (ins / del)
              </dt>
              <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                {hidden.tracked_insertion_count ?? 0} /{" "}
                {hidden.tracked_deletion_count ?? 0}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
              <dt className="text-[11px] text-tm-muted">
                Comments / Hidden Runs
              </dt>
              <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                {hidden.comment_count ?? 0} /{" "}
                {hidden.hidden_text_run_count ?? 0}
              </dd>
            </div>
          </dl>
        )}

        {isPdf && (hidden.annotations || []).length > 0 && (
          <div className="space-y-1.5">
            <p className="font-semibold text-tm-text">
              Page Annotations ({hidden.annotations.length})
            </p>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {hidden.annotations.map((ann, idx) => (
                <div
                  key={idx}
                  className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-tm-purple-light">
                      {ann.type}
                    </span>
                    {ann.bbox && (
                      <span className="font-mono text-[10px] text-tm-muted">
                        ({ann.bbox.x0}, {ann.bbox.y0}, {ann.bbox.x1},{" "}
                        {ann.bbox.y1})
                      </span>
                    )}
                  </div>
                  {ann.author && (
                    <p className="text-[11px] text-tm-muted">
                      Author: {ann.author}
                    </p>
                  )}
                  {ann.contents && (
                    <p className="mt-1 text-tm-text break-words">
                      {ann.contents}
                    </p>
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="space-y-2">
          <p className="font-semibold text-tm-text">
            Findings Linked to {current.unit_label} ({findings.length})
          </p>
          {findings.length === 0 ? (
            <p className="rounded-lg border border-tm-border bg-tm-bg/50 p-3 text-tm-muted">
              No anomalies or technical observations were triggered directly on
              this unit.
            </p>
          ) : (
            <ul className="space-y-2">
              {findings.map((f) => {
                const sevCls =
                  SEVERITY_DOT[f.severity] || SEVERITY_DOT.info;
                return (
                  <li
                    key={f.evidence_id}
                    className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 rounded-lg border border-tm-border bg-tm-bg/60 p-2.5"
                  >
                    <div className="flex items-center gap-2">
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase bg-opacity-15 ${sevCls.replace(
                          /^bg-\S+\s/,
                          ""
                        )}`}
                      >
                        {f.severity}
                      </span>
                      <span className="font-medium text-tm-text">
                        {f.title}
                      </span>
                    </div>
                    <span className="font-mono text-[11px] text-tm-muted">
                      {f.location
                        ? `bbox (${f.location.x0}, ${f.location.y0}, ${f.location.x1}, ${f.location.y1})`
                        : f.content_location || f.category}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
