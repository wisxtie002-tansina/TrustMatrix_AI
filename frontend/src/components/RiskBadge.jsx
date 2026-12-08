/**
 * Displays risk level and numeric score.
 * Never classifies missing/null risk_score as Low Risk.
 */
export function getRiskCategory(riskScore) {
  if (riskScore === null || riskScore === undefined || Number.isNaN(Number(riskScore))) {
    return {
      key: "unscored",
      label: "Unscored",
      style: "border-tm-border bg-tm-elevated text-tm-muted",
    };
  }

  const numeric = Number(riskScore);
  if (numeric < 30) {
    return {
      key: "low",
      label: "Low Risk",
      style: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
    };
  }
  if (numeric < 60) {
    return {
      key: "medium",
      label: "Medium Risk",
      style: "border-amber-500/35 bg-amber-500/10 text-amber-300",
    };
  }
  return {
    key: "high",
    label: "High Risk",
    style: "border-rose-500/35 bg-rose-500/10 text-rose-300",
  };
}

export default function RiskBadge({ score, showScore = true }) {
  const category = getRiskCategory(score);
  const formattedScore =
    category.key !== "unscored" && showScore
      ? ` (${Number(score).toFixed(Number.isInteger(Number(score)) ? 0 : 1)})`
      : "";

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${category.style}`}
    >
      {category.label}
      {formattedScore}
    </span>
  );
}
