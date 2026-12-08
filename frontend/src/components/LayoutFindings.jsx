import { EyeOff, GitCommit, LayoutGrid, ShieldAlert } from "lucide-react";

function StatBox({ label, value }) {
  return (
    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
      <dt className="text-[11px] text-tm-muted">{label}</dt>
      <dd className="mt-1 font-mono text-sm font-semibold text-tm-text">
        {value ?? 0}
      </dd>
    </div>
  );
}

export default function LayoutFindings({
  layoutSummary,
  hiddenSummary,
  revisionSummary,
}) {
  if (!layoutSummary && !hiddenSummary) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No layout or hidden-content summary available for this run.
      </div>
    );
  }

  const isPdf = (layoutSummary?.document_format || hiddenSummary?.document_format) === "pdf";

  return (
    <div className="space-y-4">
      {layoutSummary && (
        <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
            <LayoutGrid
              aria-hidden="true"
              className="h-4 w-4 text-tm-purple-light"
            />
            <span>
              {isPdf
                ? "PDF Geometric Layout & Image Structure"
                : "DOCX OOXML Flow Layout & Table Structure"}
            </span>
          </div>

          {isPdf ? (
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
              <StatBox
                label="Distinct Page Sizes"
                value={
                  (layoutSummary.distinct_page_sizes || [])
                    .map((s) => `${s.width_pt}×${s.height_pt}`)
                    .join(", ") || "—"
                }
              />
              <StatBox
                label="Embedded Images"
                value={layoutSummary.total_embedded_images}
              />
              <StatBox
                label="Out-of-Bounds Spans"
                value={layoutSummary.out_of_bounds_span_count}
              />
              <StatBox
                label="Overlapping Span Pairs"
                value={layoutSummary.overlapping_span_pair_count}
              />
              <StatBox
                label="Baseline Misalignments"
                value={layoutSummary.baseline_shift_count}
              />
            </dl>
          ) : (
            <>
              <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                <StatBox
                  label="Body Paragraphs"
                  value={layoutSummary.paragraph_count}
                />
                <StatBox label="Tables" value={layoutSummary.table_count} />
                <StatBox
                  label="OOXML Sections"
                  value={layoutSummary.section_count}
                />
                <StatBox
                  label="Explicit Page Breaks"
                  value={layoutSummary.explicit_page_break_count}
                />
                <StatBox
                  label="Floating Text Boxes"
                  value={layoutSummary.floating_textbox_count}
                />
              </dl>
              {layoutSummary.docx_pagination_note && (
                <p className="text-xs text-tm-muted">
                  {layoutSummary.docx_pagination_note}
                </p>
              )}
            </>
          )}
        </div>
      )}

      {hiddenSummary && (
        <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
          <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
            <EyeOff
              aria-hidden="true"
              className="h-4 w-4 text-tm-purple-light"
            />
            <span>Passive Hidden-Content, Revision &amp; Action Inspection</span>
          </div>

          {isPdf ? (
            <>
              <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <StatBox
                  label="Invisible Spans (3 Tr)"
                  value={hiddenSummary.total_invisible_spans}
                />
                <StatBox
                  label="White/Near-White Spans"
                  value={hiddenSummary.total_near_white_spans}
                />
                <StatBox
                  label="Annotations"
                  value={hiddenSummary.total_annotations}
                />
                <StatBox
                  label="Editable Form Fields"
                  value={hiddenSummary.total_form_fields}
                />
                <StatBox
                  label="Embedded Attachments"
                  value={(hiddenSummary.embedded_files || []).length}
                />
                <StatBox
                  label="JS / Action Indicators"
                  value={
                    (hiddenSummary.javascript_or_action_indicators || []).length
                  }
                />
              </dl>

              {(hiddenSummary.javascript_or_action_indicators || []).length >
                0 && (
                <div className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-rose-100">
                    <ShieldAlert aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>
                      Passive Action / Script Indicators (Not Executed)
                    </span>
                  </div>
                  <ul className="list-disc pl-5 font-mono text-[11px]">
                    {hiddenSummary.javascript_or_action_indicators.map(
                      (act, idx) => (
                        <li key={idx}>
                          {act.kind} at {act.location} — {act.detail}
                        </li>
                      )
                    )}
                  </ul>
                </div>
              )}
            </>
          ) : (
            <>
              <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                <StatBox
                  label="Tracked Insertions (w:ins)"
                  value={hiddenSummary.tracked_insertion_count}
                />
                <StatBox
                  label="Tracked Deletions (w:del)"
                  value={hiddenSummary.tracked_deletion_count}
                />
                <StatBox
                  label="Reviewer Comments"
                  value={hiddenSummary.comment_count}
                />
                <StatBox
                  label="Hidden Runs (w:vanish)"
                  value={hiddenSummary.hidden_text_run_count}
                />
                <StatBox
                  label="Embedded Media"
                  value={hiddenSummary.embedded_media_count}
                />
                <StatBox
                  label="External .rels Targets"
                  value={hiddenSummary.external_relationship_count}
                />
              </dl>

              {((hiddenSummary.tracked_insertions || []).length > 0 ||
                (hiddenSummary.tracked_deletions || []).length > 0) && (
                <div className="space-y-2 text-xs">
                  <p className="font-semibold text-tm-text">
                    Tracked Revision Excerpts
                  </p>
                  <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
                    {(hiddenSummary.tracked_insertions || [])
                      .slice(0, 6)
                      .map((ins, i) => (
                        <div
                          key={`ins-${i}`}
                          className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-emerald-100"
                        >
                          <span className="font-mono text-[11px] text-emerald-300">
                            + w:ins · Paragraph {ins.paragraph} · {ins.author}
                          </span>
                          <p className="mt-1 break-words">
                            {ins.text || "(whitespace/formatting insertion)"}
                          </p>
                        </div>
                      ))}
                    {(hiddenSummary.tracked_deletions || [])
                      .slice(0, 6)
                      .map((del, i) => (
                        <div
                          key={`del-${i}`}
                          className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-2.5 text-rose-100"
                        >
                          <span className="font-mono text-[11px] text-rose-300">
                            − w:del · Paragraph {del.paragraph} · {del.author}
                          </span>
                          <p className="mt-1 break-words">
                            {del.text || "(deleted token)"}
                          </p>
                        </div>
                      ))}
                  </div>
                </div>
              )}

              {(hiddenSummary.comments || []).length > 0 && (
                <div className="space-y-1.5 text-xs">
                  <p className="font-semibold text-tm-text">
                    Reviewer Comments (word/comments.xml)
                  </p>
                  <ul className="space-y-1.5">
                    {hiddenSummary.comments.slice(0, 8).map((c) => (
                      <li
                        key={c.comment_id}
                        className="rounded-lg border border-tm-border bg-tm-bg/70 p-2.5"
                      >
                        <span className="font-mono text-[11px] text-tm-purple-light">
                          Comment #{c.comment_id} · {c.author}
                          {c.date ? ` · ${c.date}` : ""}
                        </span>
                        <p className="mt-1 text-tm-text">{c.text}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {(hiddenSummary.hidden_text_runs || []).length > 0 && (
                <div className="space-y-1.5 text-xs">
                  <p className="font-semibold text-amber-200">
                    Hidden OOXML Text Runs (w:vanish / w:webHidden)
                  </p>
                  <ul className="space-y-1.5">
                    {hiddenSummary.hidden_text_runs.slice(0, 8).map((hr, i) => (
                      <li
                        key={i}
                        className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-amber-100"
                      >
                        <span className="font-mono text-[11px] text-amber-300">
                          {hr.location} ({hr.property})
                        </span>
                        <p className="mt-1 break-words">{hr.text}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              {(hiddenSummary.external_relationships || []).length > 0 && (
                <div className="space-y-1.5 text-xs">
                  <p className="font-semibold text-rose-200">
                    External Non-Hyperlink Relationships (Not Fetched)
                  </p>
                  <ul className="space-y-1 font-mono text-[11px] text-rose-200">
                    {hiddenSummary.external_relationships.map((rel, i) => (
                      <li
                        key={i}
                        className="rounded border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 break-all"
                      >
                        {rel.rels_file}#{rel.id} [{rel.type}] → {rel.target}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}

          {hiddenSummary.passive_safety_note && (
            <p className="text-[11px] text-tm-muted">
              {hiddenSummary.passive_safety_note}
            </p>
          )}
        </div>
      )}

      {revisionSummary && (
        <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-2.5 text-xs">
          <div className="flex items-center gap-2 font-semibold text-tm-text">
            <GitCommit
              aria-hidden="true"
              className="h-4 w-4 text-tm-purple-light"
            />
            <span>Incremental Save &amp; Revision Structure</span>
          </div>

          {isPdf ? (
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <StatBox
                label="%%EOF Markers"
                value={revisionSummary.eof_marker_count}
              />
              <StatBox
                label="/Prev Xref Pointers"
                value={revisionSummary.prev_pointer_count}
              />
              <StatBox
                label="Est. Incremental Saves"
                value={revisionSummary.estimated_incremental_updates}
              />
              <StatBox
                label="Trailing Bytes Past %%EOF"
                value={revisionSummary.trailing_bytes_after_last_eof}
              />
            </dl>
          ) : (
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <StatBox
                label="cp:revision Counter"
                value={revisionSummary.ooxml_revision_property ?? "Not set"}
              />
              <StatBox
                label="Track Revisions Flag"
                value={revisionSummary.track_revisions_enabled ? "On" : "Off"}
              />
              <StatBox
                label="Tracked Insertions"
                value={revisionSummary.tracked_insertion_count}
              />
              <StatBox
                label="Tracked Deletions"
                value={revisionSummary.tracked_deletion_count}
              />
            </dl>
          )}

          {revisionSummary.reconstruction_note && (
            <p className="text-tm-muted leading-relaxed">
              {revisionSummary.reconstruction_note}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
