export default function PageHeader({ title, description, badge, actions }) {
  return (
    <header className="mb-6 flex flex-col md:flex-row md:items-start md:justify-between gap-4">
      <div className="min-w-0">
        {badge && <div className="mb-2">{badge}</div>}
        <h1 className="text-2xl font-semibold tracking-tight text-tm-text">
          {title}
        </h1>
        {description && (
          <p className="mt-1.5 max-w-3xl text-sm leading-relaxed text-tm-muted">
            {description}
          </p>
        )}
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          {actions}
        </div>
      )}
    </header>
  );
}
