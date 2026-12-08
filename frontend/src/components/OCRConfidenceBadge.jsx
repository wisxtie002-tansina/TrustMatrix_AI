/**
 * Displays non-probabilistic OCR confidence bands.
 * Never claims "95% accurate" based on raw Tesseract word scores.
 */
export function resolveConfidenceBand(meanConfidence, extractionMethod) {
  if (
    extractionMethod === "native_pdf_text" ||
    extractionMethod === "native_docx_text"
  ) {
    return {
      label: "Native Digital Text (No OCR Confidence)",
      style: "border-tm-purple/35 bg-tm-purple/10 text-tm-purple-light",
    };
  }

  if (
    meanConfidence === null ||
    meanConfidence === undefined ||
    Number.isNaN(Number(meanConfidence))
  ) {
    return {
      label: "No OCR Confidence",
      style: "border-tm-border bg-tm-elevated text-tm-muted",
    };
  }

  const numeric = Number(meanConfidence);
  if (numeric >= 80) {
    return {
      label: `Higher OCR confidence (score ${numeric.toFixed(1)})`,
      style: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
    };
  }
  if (numeric >= 60) {
    return {
      label: `Moderate OCR confidence (score ${numeric.toFixed(1)})`,
      style: "border-amber-500/35 bg-amber-500/10 text-amber-300",
    };
  }
  return {
    label: `Low OCR confidence (score ${numeric.toFixed(1)})`,
    style: "border-rose-500/35 bg-rose-500/10 text-rose-300",
  };
}

export default function OCRConfidenceBadge({
  meanConfidence,
  extractionMethod,
}) {
  const band = resolveConfidenceBand(meanConfidence, extractionMethod);

  return (
    <span
      title="Tesseract word confidence is a raw engine heuristic score (0–100), not a calibrated accuracy probability."
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${band.style}`}
    >
      {band.label}
    </span>
  );
}
