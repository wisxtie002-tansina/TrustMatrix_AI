const VARIANT_STYLES = {
  connected: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  completed: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  checking: "border-tm-purple/40 bg-tm-purple/10 text-tm-purple-light",
  processing: "border-tm-purple/40 bg-tm-purple/10 text-tm-purple-light",
  queued: "border-amber-500/35 bg-amber-500/10 text-amber-300",
  planned: "border-tm-border bg-tm-elevated text-tm-muted",
  disconnected: "border-rose-500/35 bg-rose-500/10 text-rose-300",
  failed: "border-rose-500/35 bg-rose-500/10 text-rose-300",
};

const DOT_STYLES = {
  connected: "bg-emerald-400",
  completed: "bg-emerald-400",
  checking: "bg-tm-purple-light",
  processing: "bg-tm-purple-light",
  queued: "bg-amber-400",
  planned: "bg-tm-muted",
  disconnected: "bg-rose-400",
  failed: "bg-rose-400",
};

const LABELS = {
  connected: "Connected",
  disconnected: "Disconnected",
  checking: "Checking",
  queued: "Queued",
  processing: "Processing",
  completed: "Completed",
  failed: "Failed",
  planned: "Upcoming Phase",
};

export default function StatusBadge({ status = "planned", label }) {
  const normalized = String(status).toLowerCase();
  const badgeStyle = VARIANT_STYLES[normalized] || VARIANT_STYLES.planned;
  const dotStyle = DOT_STYLES[normalized] || DOT_STYLES.planned;
  const text = label || LABELS[normalized] || status;

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${badgeStyle}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${dotStyle}`} />
      <span>{text}</span>
    </span>
  );
}
