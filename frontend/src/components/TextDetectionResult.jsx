import {
  AlertTriangle,
  BrainCircuit,
  FileWarning,
  Info,
  Scale,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

const OUTCOME_THEMES = {
  "Human-like writing patterns": {
    cls: "border-emerald-500/40 bg-emerald-500/10 text-emerald-100",
    iconCls: "text-emerald-300",
    Icon: ShieldCheck,
  },
  "AI-like writing patterns": {
    cls: "border-rose-500/45 bg-rose-500/10 text-rose-100",
    iconCls: "text-rose-300",
    Icon: ShieldAlert,
  },
  "Mixed writing patterns": {
    cls: "border-amber-500/45 bg-amber-500/10 text-amber-100",
    iconCls: "text-amber-300",
    Icon: Scale,
  },
  Inconclusive: {
    cls: "border-sky-500/40 bg-sky-500/10 text-sky-100",
    iconCls: "text-sky-300",
    Icon: Info,
  },
  "Insufficient text": {
    cls: "border-amber-500/40 bg-amber-500/10 text-amber-100",
    iconCls: "text-amber-300",
    Icon: FileWarning,
  },
  "Model unavailable": {
    cls: "border-tm-purple/40 bg-tm-purple/10 text-tm-text",
    iconCls: "text-tm-purple-light",
    Icon: BrainCircuit,
  },
};

const EVAL_LABELS = {
  trained_and_evaluated: "Trained & Evaluated (Held-Out Verified)",
  loaded_evaluation_incomplete: "Model Loaded · Predictions Withheld (Eval Incomplete)",
  model_unavailable: "Model Unavailable (Untrained)",
  insufficient_evidence: "Insufficient Evidence (Short Text)",
};

export default function TextDetectionResult({ result }) {
  if (!result || !result.detection_run_id) {
    return null;
  }

  const outcome = result.overall_classification || "Inconclusive";
  const theme = OUTCOME_THEMES[outcome] || OUTCOME_THEMES.Inconclusive;
  const OutcomeIcon = theme.Icon;

  const hasRawScore =
    result.raw_model_score !== null && result.raw_model_score !== undefined;
  const hasCalProb =
    result.is_calibrated &&
    result.calibrated_probability !== null &&
    result.calibrated_probability !== undefined;

  return (
    <div className="space-y-4">
      {/* Primary Outcome Banner */}
      <div className={`rounded-xl border p-4 space-y-3 ${theme.cls}`}>
        <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-3">
          <div className="flex items-start gap-3">
            <OutcomeIcon
              aria-hidden="true"
              className={`mt-0.5 h-5 w-5 shrink-0 ${theme.iconCls}`}
            />
            <div>
              <p className="text-sm font-semibold">{outcome}</p>
              <p className="mt-0.5 font-mono text-[11px] opacity-85">
                Run {result.detection_run_id.slice(0, 8)} · Source:{" "}
                {result.text_source || "stored_text"}
                {result.selected_ocr_pages?.length > 0
                  ? ` (pages ${result.selected_ocr_pages.join(", ")})`
                  : ""}{" "}
                · {result.processing_time_ms ?? 0} ms
                {result.inference_latency_ms != null
                  ? ` (ML ${Number(result.inference_latency_ms).toFixed(1)} ms)`
                  : ""}
              </p>
            </div>
          </div>

          <div className="rounded-lg border border-white/15 bg-black/25 px-3 py-1.5 text-xs">
            <span className="text-tm-muted">Status: </span>
            <strong className="font-semibold text-tm-text">
              {EVAL_LABELS[result.evaluation_status] ||
                result.evaluation_status ||
                "Unknown"}
            </strong>
          </div>
        </div>

        {outcome === "Model unavailable" && (
          <p className="text-xs leading-relaxed opacity-95 border-t border-white/15 pt-2.5">
            {result.confidence_note ? `${result.confidence_note} ` : ""}
            {result.evaluation_status === "loaded_evaluation_incomplete" ? (
              <>
                Independent held-out evaluation has not been completed for{" "}
                <strong className="capitalize">{result.language}</strong>, so ML
                predictions are withheld.
              </>
            ) : (
              <>
                No verified, evaluated classifier artifact is active for{" "}
                <strong className="capitalize">{result.language}</strong>.
              </>
            )}{" "}
            All NLP features, repetition ratios, and segment measurements below
            were computed directly from your text without substituting heuristic
            scores for ML predictions.
          </p>
        )}

        {outcome === "Insufficient text" && (
          <p className="text-xs leading-relaxed opacity-95 border-t border-white/15 pt-2.5">
            {result.confidence_note ||
              "Submitted passage is too short for reliable statistical or machine learning classification."}
          </p>
        )}
      </div>

      {/* Explicit Separation of Raw Score, Calibrated Probability, Confidence Band, and Model Info */}
      <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-3.5">
          <dt className="text-tm-muted">1. Raw Model Score</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-tm-text">
            {hasRawScore
              ? `${result.raw_model_score >= 0 ? "+" : ""}${Number(
                  result.raw_model_score
                ).toFixed(4)}`
              : "Unavailable"}
          </dd>
          <p className="mt-1 text-[11px] text-tm-muted">
            Linear log-odds decision value — never a probability.
          </p>
        </div>

        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-3.5">
          <dt className="text-tm-muted">2. Calibrated Probability</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-tm-purple-light">
            {hasCalProb
              ? `${(Number(result.calibrated_probability) * 100).toFixed(1)}% (AI-like class)`
              : "Not available"}
          </dd>
          <p className="mt-1 text-[11px] text-tm-muted">
            {hasCalProb
              ? `Platt/sigmoid calibrated estimate (clamped 1%–99%, never proof of authenticity${
                  result.calibration_details?.held_out_reference?.brier_score !=
                  null
                    ? `; held-out Brier ${Number(
                        result.calibration_details.held_out_reference.brier_score
                      ).toFixed(3)}`
                    : ""
                }).`
              : "Shown only when probability calibration was fitted on validation data."}
          </p>
        </div>

        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-3.5">
          <dt className="text-tm-muted">3. Confidence Band</dt>
          <dd className="mt-1 text-sm font-semibold text-tm-text">
            {result.confidence_band || "Withheld"}
          </dd>
          <p className="mt-1 text-[11px] text-tm-muted">
            {result.confidence_note ||
              "Assigned only when backed by calibration and held-out validation."}
          </p>
        </div>

        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-3.5">
          <dt className="text-tm-muted">4. Classifier Artifact</dt>
          <dd className="mt-1 font-mono text-xs font-semibold text-tm-text break-all">
            {result.model_name || "None"}
            {result.model_version ? ` (v${result.model_version})` : ""}
          </dd>
          <p className="mt-1 text-[11px] text-tm-muted capitalize">
            Language track: {result.language || "—"} · Training:{" "}
            {result.model_training_status || "untrained"}
            {result.dataset_version ? ` · ${result.dataset_version}` : ""}
          </p>
        </div>
      </dl>

      {/* Rule-Based Linguistic Indicators (Explicitly Separated from ML) */}
      {result.rule_based_indicators &&
        result.rule_based_indicators.length > 0 && (
          <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-2.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="font-semibold text-tm-text">
                Rule-Based Linguistic Indicators (Observational Only)
              </p>
              <span className="text-[11px] text-tm-muted">
                Separate from ML classifier predictions
              </span>
            </div>
            <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
              {result.rule_based_indicators.map((ind) => (
                <div
                  key={ind.indicator_id}
                  className="rounded-lg border border-tm-border bg-tm-bg/60 p-3 space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-tm-text">{ind.label}</span>
                    <span className="font-mono text-[11px] text-tm-purple-light">
                      {ind.measured_value}
                    </span>
                  </div>
                  <p className="text-[11px] text-tm-muted leading-relaxed">
                    {ind.note}
                  </p>
                </div>
              ))}
            </div>
          </div>
        )}

      {/* Warnings */}
      {result.warnings && result.warnings.length > 0 && (
        <div className="space-y-1.5">
          {result.warnings.map((warn, idx) => (
            <div
              key={idx}
              className="flex items-start gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
            >
              <AlertTriangle
                aria-hidden="true"
                className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300"
              />
              <span>{warn}</span>
            </div>
          ))}
        </div>
      )}

      {/* Methodological & Editing Limitations */}
      {result.limitations && result.limitations.length > 0 && (
        <div className="rounded-xl border border-amber-500/25 bg-amber-500/5 p-3.5 space-y-2 text-xs">
          <div className="flex items-center gap-2 font-semibold text-amber-200">
            <Info aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>Detection Scope &amp; Interpretive Limitations</span>
          </div>
          <ul className="list-disc pl-5 space-y-1 text-tm-muted leading-relaxed">
            {result.limitations.map((lim, idx) => (
              <li key={idx}>{lim}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
