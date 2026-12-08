import { Lightbulb } from "lucide-react";

const DIRECTION_BADGES = {
  ai_like_indicator: {
    label: "AI-Like Signal",
    cls: "border-amber-500/45 bg-amber-500/15 text-amber-200",
  },
  human_like_indicator: {
    label: "Human-Like Signal",
    cls: "border-emerald-500/45 bg-emerald-500/15 text-emerald-200",
  },
  neutral_observation: {
    label: "Measured Observation",
    cls: "border-tm-border bg-tm-elevated text-tm-muted",
  },
};

export default function ExplanationPanel({ explanations = [] }) {
  if (!explanations || explanations.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No feature explanations were generated for this run.
      </div>
    );
  }

  return (
    <div className="space-y-3" aria-label="Explainable AI feature findings">
      {explanations.map((item) => {
        const badge =
          DIRECTION_BADGES[item.direction] || DIRECTION_BADGES.neutral_observation;

        return (
          <article
            key={item.explanation_id || item.observed_feature}
            className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3 text-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Lightbulb
                  aria-hidden="true"
                  className="h-4 w-4 shrink-0 text-tm-purple-light"
                />
                <span className="font-semibold text-tm-text">
                  {item.observed_feature}
                </span>
              </div>
              <span
                className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${badge.cls}`}
              >
                {badge.label}
              </span>
            </div>

            <div className="rounded-lg border border-tm-border bg-tm-bg/70 px-3 py-2 font-mono text-[11px] text-tm-purple-light break-words">
              {item.observed_value}
            </div>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              <div className="rounded-lg border border-tm-border bg-tm-bg/50 p-3">
                <p className="text-[11px] font-semibold text-tm-muted">
                  Comparison / Model Contribution
                </p>
                <p className="mt-1 leading-relaxed text-tm-text break-words">
                  {item.comparison_or_contribution}
                </p>
              </div>

              <div className="rounded-lg border border-tm-border bg-tm-bg/50 p-3">
                <p className="text-[11px] font-semibold text-tm-purple-light">
                  Interpretation
                </p>
                <p className="mt-1 leading-relaxed text-tm-text">
                  {item.interpretation}
                </p>
              </div>

              <div className="rounded-lg border border-amber-500/25 bg-amber-500/5 p-3">
                <p className="text-[11px] font-semibold text-amber-200">
                  Limitation
                </p>
                <p className="mt-1 leading-relaxed text-tm-muted">
                  {item.limitation}
                </p>
              </div>
            </div>
          </article>
        );
      })}
    </div>
  );
}
