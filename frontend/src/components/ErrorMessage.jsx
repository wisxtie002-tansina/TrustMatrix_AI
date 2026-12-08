import { AlertCircle, RefreshCw } from "lucide-react";

export default function ErrorMessage({
  title = "Unable to load data",
  message,
  onRetry,
}) {
  if (!message) return null;

  return (
    <div
      role="alert"
      className="rounded-xl border border-rose-500/35 bg-rose-950/30 p-4 text-rose-100"
    >
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="flex items-start gap-3 min-w-0">
          <AlertCircle
            aria-hidden="true"
            className="mt-0.5 h-5 w-5 shrink-0 text-rose-400"
          />
          <div className="min-w-0">
            <p className="text-sm font-semibold text-rose-200">{title}</p>
            <p className="mt-0.5 text-xs leading-relaxed text-rose-200/90 break-words">
              {message}
            </p>
          </div>
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center justify-center gap-1.5 self-start sm:self-center rounded-lg border border-rose-400/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-100 transition hover:bg-rose-500/25 focus:outline-none focus-visible:ring-2 focus-visible:ring-rose-400"
          >
            <RefreshCw aria-hidden="true" className="h-3.5 w-3.5" />
            <span>Retry</span>
          </button>
        )}
      </div>
    </div>
  );
}
