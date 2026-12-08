import { AlertTriangle, FileDiff, Info } from "lucide-react";

const STATUS_LABELS = {
  consistent: {
    label: "Consistent",
    cls: "border-emerald-500/35 bg-emerald-500/10 text-emerald-200",
  },
  native_extraction_reused: {
    label: "Native Stream Stored (Use Force OCR for Pixel Diff)",
    cls: "border-tm-purple/40 bg-tm-purple/10 text-tm-purple-light",
  },
  scanned_page_no_native_text: {
    label: "Scanned Page (No Native PDF Text)",
    cls: "border-sky-500/35 bg-sky-500/10 text-sky-200",
  },
  minor_ocr_variance: {
    label: "Minor OCR Variance",
    cls: "border-amber-500/35 bg-amber-500/10 text-amber-200",
  },
  notable_discrepancy: {
    label: "Notable Text Discrepancy",
    cls: "border-rose-500/35 bg-rose-500/10 text-rose-200",
  },
  empty_both: {
    label: "No Text on Page",
    cls: "border-tm-border bg-tm-elevated text-tm-muted",
  },
};

export default function OCRComparisonViewer({ ocrComparison }) {
  if (!ocrComparison) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No OCR vs. native PDF comparison summary available.
      </div>
    );
  }

  const pages = ocrComparison.pages || [];

  return (
    <div className="space-y-4">
      {ocrComparison.limitation_note && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs leading-relaxed text-amber-100">
          <AlertTriangle
            aria-hidden="true"
            className="mt-0.5 h-4 w-4 shrink-0 text-amber-300"
          />
          <p>{ocrComparison.limitation_note}</p>
        </div>
      )}

      {!ocrComparison.available ? (
        <div className="rounded-xl border border-tm-border bg-tm-sidebar p-5 text-xs space-y-2">
          <div className="flex items-center gap-2 font-semibold text-tm-text">
            <Info
              aria-hidden="true"
              className="h-4 w-4 text-tm-purple-light"
            />
            <span>{ocrComparison.message}</span>
          </div>
          {ocrComparison.status === "unavailable" && (
            <p className="text-tm-muted leading-relaxed">
              Per forensic reliability rules, TrustMatrix does not silently
              re-run OCR during forensic analysis. Run OCR above (optionally
              enabling <strong>Force OCR on digital PDF/DOCX</strong> to render
              page pixels through Tesseract), then click{" "}
              <strong>Re-run Forensic Analysis</strong> to compare both streams.
            </p>
          )}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-tm-border bg-tm-bg/60 p-3.5 text-xs">
            <div className="flex items-center gap-2 font-medium text-tm-text">
              <FileDiff
                aria-hidden="true"
                className="h-4 w-4 text-tm-purple-light"
              />
              <span>{ocrComparison.message}</span>
            </div>
            {ocrComparison.average_character_similarity !== null &&
              ocrComparison.average_character_similarity !== undefined && (
                <span className="font-mono text-tm-purple-light">
                  Mean Similarity:{" "}
                  {(ocrComparison.average_character_similarity * 100).toFixed(
                    1
                  )}
                  %
                </span>
              )}
          </div>

          <div className="space-y-3">
            {pages.map((pg) => {
              const badge = STATUS_LABELS[pg.comparison_status] || {
                label: pg.comparison_status,
                cls: "border-tm-border bg-tm-elevated text-tm-muted",
              };

              return (
                <div
                  key={pg.page_number}
                  className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-tm-border pb-2.5">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-tm-text">
                        Page {pg.page_number}
                      </span>
                      {pg.ocr_extraction_method && (
                        <span className="font-mono text-[11px] text-tm-muted">
                          ({pg.ocr_extraction_method})
                        </span>
                      )}
                    </div>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${badge.cls}`}
                    >
                      {badge.label}
                    </span>
                  </div>

                  {pg.note && <p className="text-tm-muted">{pg.note}</p>}

                  <dl className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                      <dt className="text-[11px] text-tm-muted">
                        Character Similarity
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                        {pg.character_similarity !== null &&
                        pg.character_similarity !== undefined
                          ? `${(pg.character_similarity * 100).toFixed(1)}%`
                          : "—"}
                      </dd>
                    </div>
                    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                      <dt className="text-[11px] text-tm-muted">
                        Char Diff Count
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                        {pg.character_difference_count ?? "—"}
                      </dd>
                    </div>
                    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                      <dt className="text-[11px] text-tm-muted">
                        Token Order Similarity
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                        {pg.text_order_similarity !== null &&
                        pg.text_order_similarity !== undefined
                          ? `${(pg.text_order_similarity * 100).toFixed(1)}%`
                          : "—"}
                      </dd>
                    </div>
                    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                      <dt className="text-[11px] text-tm-muted">
                        Words (Native / OCR)
                      </dt>
                      <dd className="mt-0.5 font-mono font-semibold text-tm-text">
                        {pg.native_word_count} / {pg.ocr_word_count}
                      </dd>
                    </div>
                  </dl>

                  {((pg.missing_in_ocr || []).length > 0 ||
                    (pg.additional_in_ocr || []).length > 0) && (
                    <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                      <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                        <p className="text-[11px] font-medium text-tm-muted">
                          Tokens in Native Stream Only (Missing in OCR)
                        </p>
                        <p className="mt-1 font-mono text-[11px] text-amber-200 break-words">
                          {(pg.missing_in_ocr || []).length > 0
                            ? pg.missing_in_ocr.join(", ")
                            : "None"}
                        </p>
                      </div>
                      <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
                        <p className="text-[11px] font-medium text-tm-muted">
                          Tokens in OCR Only (Additional in OCR)
                        </p>
                        <p className="mt-1 font-mono text-[11px] text-sky-200 break-words">
                          {(pg.additional_in_ocr || []).length > 0
                            ? pg.additional_in_ocr.join(", ")
                            : "None"}
                        </p>
                      </div>
                    </div>
                  )}

                  {(pg.native_excerpt || pg.ocr_excerpt) && (
                    <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                      <div className="rounded-lg border border-tm-border bg-tm-bg/70 p-2.5">
                        <p className="mb-1 text-[11px] font-semibold text-tm-muted">
                          Normalized Native PDF Excerpt
                        </p>
                        <p className="font-sans text-xs text-tm-text break-words">
                          {pg.native_excerpt || "(Empty native text layer)"}
                        </p>
                      </div>
                      <div className="rounded-lg border border-tm-border bg-tm-bg/70 p-2.5">
                        <p className="mb-1 text-[11px] font-semibold text-tm-muted">
                          Normalized Stored OCR Excerpt
                        </p>
                        <p className="font-sans text-xs text-tm-text break-words">
                          {pg.ocr_excerpt || "(Empty OCR output)"}
                        </p>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
