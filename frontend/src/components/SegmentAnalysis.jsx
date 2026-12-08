import { useMemo, useState } from "react";
import { ChevronRight, Layers } from "lucide-react";

const CLASSIFICATION_STYLES = {
  "AI-like writing patterns":
    "border-rose-500/45 bg-rose-500/15 text-rose-200",
  "Human-like writing patterns":
    "border-emerald-500/45 bg-emerald-500/15 text-emerald-200",
  "Mixed writing patterns":
    "border-amber-500/45 bg-amber-500/15 text-amber-200",
  Inconclusive: "border-sky-500/40 bg-sky-500/15 text-sky-200",
  "Model unavailable":
    "border-tm-purple/40 bg-tm-purple/15 text-tm-purple-light",
  "Insufficient text for reliable classification.":
    "border-tm-border bg-tm-elevated text-tm-muted",
};

export default function SegmentAnalysis({ segments = [], summary = null }) {
  const [segmentType, setSegmentType] = useState("paragraph");
  const [onlyAiLike, setOnlyAiLike] = useState(false);

  const filtered = useMemo(() => {
    return segments.filter((seg) => {
      if (seg.segment_type !== segmentType) return false;
      if (onlyAiLike && !seg.potentially_ai_like) return false;
      return true;
    });
  }, [segments, segmentType, onlyAiLike]);

  return (
    <div className="space-y-4 text-xs">
      {/* Controls & Summary Bar */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 rounded-xl border border-tm-border bg-tm-bg/70 p-3.5">
        <div className="flex flex-wrap items-center gap-2">
          <div
            role="group"
            aria-label="Segment granularity"
            className="inline-flex rounded-lg border border-tm-border bg-tm-sidebar p-0.5"
          >
            <button
              type="button"
              onClick={() => setSegmentType("paragraph")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                segmentType === "paragraph"
                  ? "bg-tm-purple text-white"
                  : "text-tm-muted hover:text-tm-text"
              }`}
            >
              Paragraphs ({summary?.analyzed_paragraphs ?? 0})
            </button>
            <button
              type="button"
              onClick={() => setSegmentType("sentence")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                segmentType === "sentence"
                  ? "bg-tm-purple text-white"
                  : "text-tm-muted hover:text-tm-text"
              }`}
            >
              Sentences ({summary?.analyzed_sentences ?? 0})
            </button>
          </div>

          <label className="inline-flex items-center gap-1.5 text-xs text-tm-muted cursor-pointer select-none ml-1">
            <input
              type="checkbox"
              checked={onlyAiLike}
              onChange={(e) => setOnlyAiLike(e.target.checked)}
              className="h-3.5 w-3.5 rounded border-tm-border accent-tm-purple"
            />
            <span>Show potentially AI-like portions only</span>
          </label>
        </div>

        {summary && (
          <div className="flex flex-wrap items-center gap-2 text-[11px] text-tm-muted">
            <span>
              Scored:{" "}
              <strong className="text-tm-text">
                {segmentType === "paragraph"
                  ? summary.scored_paragraphs
                  : summary.scored_sentences}
              </strong>
            </span>
            <span>·</span>
            <span>
              Short / Insufficient:{" "}
              <strong className="text-tm-text">
                {segmentType === "paragraph"
                  ? summary.insufficient_paragraphs
                  : summary.insufficient_sentences}
              </strong>
            </span>
            <span>·</span>
            <span>
              Potentially AI-like:{" "}
              <strong className="text-rose-300">
                {segmentType === "paragraph"
                  ? summary.potentially_ai_like_paragraphs
                  : summary.potentially_ai_like_sentences}
              </strong>
            </span>
          </div>
        )}
      </div>

      <p className="text-[11px] text-tm-muted">
        Note: Document-level results are never computed by averaging sentence
        probabilities. Segment indicators highlight localized patterns and carry
        higher variance than full-document evaluation.
      </p>

      {filtered.length === 0 ? (
        <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-tm-border bg-tm-sidebar px-4 py-8 text-center text-tm-muted">
          <Layers aria-hidden="true" className="h-5 w-5 text-tm-purple-light" />
          <p>
            {onlyAiLike
              ? `No ${segmentType} segments were flagged as potentially AI-like in this run.`
              : `No ${segmentType} segments available.`}
          </p>
        </div>
      ) : (
        <div
          aria-label={`Analyzed ${segmentType} segments`}
          className="space-y-2.5"
        >
          {filtered.map((seg, idx) => {
            const badgeStyle =
              CLASSIFICATION_STYLES[seg.classification] ||
              CLASSIFICATION_STYLES["Insufficient text for reliable classification."];

            return (
              <details
                key={seg.segment_id}
                open={idx < 2 || seg.potentially_ai_like}
                className={`group rounded-xl border bg-tm-sidebar ${
                  seg.potentially_ai_like
                    ? "border-rose-500/40"
                    : "border-tm-border"
                }`}
              >
                <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 px-4 py-3 select-none hover:bg-tm-elevated/60 rounded-xl">
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <ChevronRight
                      aria-hidden="true"
                      className="h-4 w-4 shrink-0 text-tm-muted transition-transform group-open:rotate-90"
                    />
                    <span className="font-mono font-semibold text-tm-purple-light">
                      {seg.segment_id.toUpperCase()}
                    </span>
                    <span className="rounded-md border border-tm-border bg-tm-bg/70 px-2 py-0.5 text-[11px] capitalize text-tm-text">
                      {seg.language} · {seg.word_count} words
                    </span>
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${badgeStyle}`}
                    >
                      {seg.classification}
                    </span>
                  </div>

                  {seg.raw_model_score !== null &&
                    seg.raw_model_score !== undefined && (
                      <span className="font-mono text-[11px] text-tm-muted">
                        Raw: {seg.raw_model_score >= 0 ? "+" : ""}
                        {Number(seg.raw_model_score).toFixed(3)}
                        {seg.calibrated_probability !== null &&
                        seg.calibrated_probability !== undefined
                          ? ` · Cal: ${(
                              Number(seg.calibrated_probability) * 100
                            ).toFixed(1)}%`
                          : ""}
                      </span>
                    )}
                </summary>

                <div className="border-t border-tm-border px-4 py-3.5 space-y-3 bg-tm-bg/40 rounded-b-xl">
                  <div>
                    <p className="text-[11px] font-semibold text-tm-muted">
                      Preserved Original Segment Text
                    </p>
                    <pre className="mt-1.5 max-h-48 overflow-auto rounded-lg border border-tm-border bg-tm-sidebar p-3 font-sans text-xs leading-relaxed whitespace-pre-wrap break-words text-tm-text">
                      {seg.original_text}
                    </pre>
                  </div>

                  {seg.measured_features && (
                    <div className="flex flex-wrap gap-2 text-[11px]">
                      <span className="rounded-md border border-tm-border bg-tm-sidebar px-2.5 py-1 text-tm-muted">
                        TTR:{" "}
                        <strong className="font-mono text-tm-text">
                          {Number(
                            seg.measured_features.type_token_ratio ?? 0
                          ).toFixed(2)}
                        </strong>
                      </span>
                      <span className="rounded-md border border-tm-border bg-tm-sidebar px-2.5 py-1 text-tm-muted">
                        MATTR:{" "}
                        <strong className="font-mono text-tm-text">
                          {Number(
                            seg.measured_features.lexical_diversity_mattr ?? 0
                          ).toFixed(2)}
                        </strong>
                      </span>
                      <span className="rounded-md border border-tm-border bg-tm-sidebar px-2.5 py-1 text-tm-muted">
                        Duplicate Bigrams:{" "}
                        <strong className="font-mono text-tm-text">
                          {(
                            Number(
                              seg.measured_features.duplicate_bigram_ratio ?? 0
                            ) * 100
                          ).toFixed(1)}
                          %
                        </strong>
                      </span>
                      <span className="rounded-md border border-tm-border bg-tm-sidebar px-2.5 py-1 text-tm-muted">
                        Function Words:{" "}
                        <strong className="font-mono text-tm-text">
                          {(
                            Number(
                              seg.measured_features.function_word_ratio ?? 0
                            ) * 100
                          ).toFixed(1)}
                          %
                        </strong>
                      </span>
                    </div>
                  )}

                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    <div className="rounded-lg border border-tm-border bg-tm-sidebar p-2.5">
                      <p className="text-[11px] font-semibold text-tm-purple-light">
                        Segment Explanation
                      </p>
                      <p className="mt-0.5 text-tm-text leading-relaxed">
                        {seg.explanation}
                      </p>
                    </div>
                    <div className="rounded-lg border border-amber-500/25 bg-amber-500/5 p-2.5">
                      <p className="text-[11px] font-semibold text-amber-200">
                        Segment Limitation
                      </p>
                      <p className="mt-0.5 text-tm-muted leading-relaxed">
                        {seg.limitations}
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
