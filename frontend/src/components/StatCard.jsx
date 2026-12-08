const ACCENT_STYLES = {
  purple: "border-tm-purple/30 bg-tm-purple/10 text-tm-purple-light",
  emerald: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
  amber: "border-amber-500/30 bg-amber-500/10 text-amber-300",
  rose: "border-rose-500/30 bg-rose-500/10 text-rose-300",
};

export default function StatCard({
  label,
  value,
  subtitle,
  icon: Icon,
  accent = "purple",
}) {
  const iconStyle = ACCENT_STYLES[accent] || ACCENT_STYLES.purple;

  return (
    <div className="rounded-xl border border-tm-border bg-tm-card p-5 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-medium uppercase tracking-wider text-tm-muted">
            {label}
          </p>
          <p className="mt-2 text-2xl sm:text-3xl font-semibold tracking-tight text-tm-text tabular-nums">
            {value}
          </p>
        </div>
        {Icon && (
          <div
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border ${iconStyle}`}
          >
            <Icon aria-hidden="true" className="h-5 w-5" />
          </div>
        )}
      </div>
      {subtitle && <p className="mt-2.5 text-xs text-tm-muted">{subtitle}</p>}
    </div>
  );
}
