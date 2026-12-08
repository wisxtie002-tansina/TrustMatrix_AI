import { CheckCircle2, History } from "lucide-react";

function formatTimestamp(isoString) {
  if (!isoString) return "—";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export default function DetectionHistory({
  runs = [],
  activeRunId,
  onSelectRun,
  isSwitching = false,
}) {
  if (!runs || runs.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-tm-border bg-tm-sidebar p-6 text-center text-xs text-tm-muted">
        No previous AI text detection runs are stored for this scan.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-xs text-tm-muted">
        <History aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
        <span>
          {runs.length} non-overwriting analysis run(s) stored in{" "}
          <code className="font-mono text-tm-text">
            trustmatrix.detection_results
          </code>
        </span>
      </div>

      <div className="tm-table-wrapper rounded-xl border border-tm-border bg-tm-sidebar">
        <table className="tm-responsive-table text-left text-xs">
          <thead className="bg-tm-card text-tm-muted border-b border-tm-border">
            <tr>
              <th className="px-3.5 py-2.5 font-medium">Run ID</th>
              <th className="px-3.5 py-2.5 font-medium">Timestamp</th>
              <th className="px-3.5 py-2.5 font-medium">Source &amp; Lang</th>
              <th className="px-3.5 py-2.5 font-medium">Outcome</th>
              <th className="px-3.5 py-2.5 font-medium">Raw / Calibrated</th>
              <th className="px-3.5 py-2.5 font-medium text-right">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-tm-border/60">
            {runs.map((run, idx) => {
              const isCurrent = run.detection_run_id === activeRunId;
              return (
                <tr
                  key={run.detection_run_id}
                  className={isCurrent ? "bg-tm-purple/10" : ""}
                >
                  <td data-label="Run ID" className="px-3.5 py-2.5 font-mono text-tm-text">
                    {idx === 0 ? "Latest · " : ""}
                    {run.detection_run_id.slice(0, 8)}
                  </td>
                  <td data-label="Timestamp" className="px-3.5 py-2.5 text-tm-muted">
                    {formatTimestamp(run.created_at)}
                  </td>
                  <td data-label="Source & Lang" className="px-3.5 py-2.5 text-tm-text">
                    <span className="capitalize">{run.language || "—"}</span>
                    {run.text_source ? (
                      <span className="ml-1.5 font-mono text-[11px] text-tm-muted">
                        ({run.text_source})
                      </span>
                    ) : null}
                  </td>
                  <td data-label="Outcome" className="px-3.5 py-2.5 font-medium text-tm-text">
                    {run.overall_classification || "—"}
                  </td>
                  <td data-label="Raw / Calibrated" className="px-3.5 py-2.5 font-mono text-tm-muted">
                    {run.raw_model_score !== null && run.raw_model_score !== undefined
                      ? `${run.raw_model_score >= 0 ? "+" : ""}${Number(
                          run.raw_model_score
                        ).toFixed(3)}`
                      : "—"}
                    {" / "}
                    {run.calibrated_probability !== null &&
                    run.calibrated_probability !== undefined
                      ? `${(Number(run.calibrated_probability) * 100).toFixed(1)}%`
                      : "uncalibrated"}
                  </td>
                  <td data-label="Action" className="px-3.5 py-2.5 text-right">
                    {isCurrent ? (
                      <span className="inline-flex items-center gap-1 text-emerald-300 font-medium">
                        <CheckCircle2 aria-hidden="true" className="h-3.5 w-3.5" />
                        <span>Viewing</span>
                      </span>
                    ) : (
                      <button
                        type="button"
                        disabled={isSwitching}
                        onClick={() => onSelectRun?.(run.detection_run_id)}
                        className="rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-2.5 py-1 text-[11px] font-medium text-tm-purple-light transition hover:bg-tm-purple/25 disabled:opacity-50"
                      >
                        Inspect Run
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
