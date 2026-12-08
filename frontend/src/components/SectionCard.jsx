export default function SectionCard({
  title,
  subtitle,
  action,
  children,
  className = "",
}) {
  const hasHeader = Boolean(title || subtitle || action);

  return (
    <section
      className={`rounded-xl border border-tm-border bg-tm-card shadow-sm ${className}`}
    >
      {hasHeader && (
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 border-b border-tm-border px-5 py-4">
          <div className="min-w-0">
            {title && (
              <h2 className="text-base font-semibold text-tm-text tracking-tight">
                {title}
              </h2>
            )}
            {subtitle && (
              <p className="mt-0.5 text-xs text-tm-muted">{subtitle}</p>
            )}
          </div>
          {action && <div className="shrink-0">{action}</div>}
        </div>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}
