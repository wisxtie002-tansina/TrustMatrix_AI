/**
 * Phase 14: status of one analysis module for a scan, exactly as reported by the overview API.
 * "Pending" means the analysis has not been run; it never implies a clean result.
 */
export const MODULE_STATUS = {
  completed: { label: "Completed", cls: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300", dot: "bg-emerald-400" },
  processing: { label: "Processing", cls: "border-tm-purple/40 bg-tm-purple/10 text-tm-purple-light", dot: "bg-tm-purple-light" },
  pending: { label: "Pending", cls: "border-tm-border bg-tm-elevated text-tm-muted", dot: "bg-tm-muted" },
  failed: { label: "Failed", cls: "border-rose-500/35 bg-rose-500/10 text-rose-300", dot: "bg-rose-400" },
  not_applicable: { label: "Not Applicable", cls: "border-tm-border bg-transparent text-tm-muted/80", dot: "bg-tm-border" },
  insufficient_evidence: {
    label: "Insufficient Evidence",
    cls: "border-amber-500/35 bg-amber-500/10 text-amber-300",
    dot: "bg-amber-400",
  },
};

export const RISK_LEVEL_STYLE = {
  Low: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  Moderate: "border-amber-500/35 bg-amber-500/10 text-amber-300",
  High: "border-rose-500/35 bg-rose-500/10 text-rose-300",
  Critical: "border-rose-600/50 bg-rose-600/20 text-rose-200",
  "Insufficient Evidence": "border-slate-500/40 bg-slate-500/10 text-slate-300",
};

export function RiskLevelBadge({ level, score }) {
  if (!level) {
    return (
      <span className="inline-flex items-center rounded-full border border-tm-border px-2.5 py-0.5 text-xs text-tm-muted whitespace-nowrap">
        Not assessed
      </span>
    );
  }
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${
        RISK_LEVEL_STYLE[level] || RISK_LEVEL_STYLE["Insufficient Evidence"]
      }`}
    >
      {level}
      {score !== null && score !== undefined ? ` · ${score}` : ""}
    </span>
  );
}

export default function ModuleStatusBadge({ status }) {
  const s = MODULE_STATUS[status] || MODULE_STATUS.pending;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${s.cls}`}>
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${s.dot}`} />
      {s.label}
    </span>
  );
}
