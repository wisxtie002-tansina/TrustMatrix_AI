import StatusBadge from "./StatusBadge.jsx";
import OCRConfidenceBadge from "./OCRConfidenceBadge.jsx";

const OCR_STATUS_MAP = {
  not_started: { variant: "planned", label: "Not Started" },
  processing: { variant: "processing", label: "Processing OCR" },
  completed: { variant: "completed", label: "OCR Completed" },
  partial: { variant: "queued", label: "Partial (Empty Pages)" },
  failed: { variant: "failed", label: "OCR Failed" },
};

const LANG_LABELS = {
  bn: "Bangla (বাংলা)",
  en: "English",
  "bn+en": "Mixed (Bangla + English)",
  unknown: "Unknown / Empty",
};

const METHOD_LABELS = {
  tesseract_ocr: "Tesseract Printed OCR",
  native_pdf_text: "Native PDF Digital Text",
  native_docx_text: "Native DOCX Text",
};

export default function OCRStatusCard({ summary }) {
  if (!summary) return null;

  const statusMeta =
    OCR_STATUS_MAP[summary.ocr_status] || OCR_STATUS_MAP.not_started;
  const detectedLang =
    LANG_LABELS[summary.language_detected] || summary.language_detected || "—";
  const methodsText =
    summary.extraction_methods && summary.extraction_methods.length > 0
      ? summary.extraction_methods
          .map((m) => METHOD_LABELS[m] || m)
          .join(" + ")
      : "—";

  const primaryMethod = summary.extraction_methods?.[0] || null;

  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5 text-xs">
      <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
        <p className="text-tm-muted">OCR Status</p>
        <div className="mt-1.5">
          <StatusBadge status={statusMeta.variant} label={statusMeta.label} />
        </div>
      </div>

      <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
        <p className="text-tm-muted">Detected Script</p>
        <p className="mt-1.5 font-medium text-tm-text">{detectedLang}</p>
      </div>

      <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
        <p className="text-tm-muted">Extraction Method</p>
        <p className="mt-1.5 font-medium text-tm-text">{methodsText}</p>
      </div>

      <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
        <p className="text-tm-muted">Pages &amp; Words</p>
        <p className="mt-1.5 font-medium text-tm-text tabular-nums">
          {summary.page_count} unit{summary.page_count === 1 ? "" : "s"} ·{" "}
          {(summary.total_word_count || 0).toLocaleString()} words (
          {summary.total_processing_time_ms || 0} ms)
        </p>
      </div>

      <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
        <p className="text-tm-muted">Confidence Indicator</p>
        <div className="mt-1.5">
          <OCRConfidenceBadge
            meanConfidence={summary.overall_mean_confidence}
            extractionMethod={primaryMethod}
          />
        </div>
      </div>
    </div>
  );
}
