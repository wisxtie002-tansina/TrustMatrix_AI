import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  ChevronDown,
  ClipboardList,
  FileSearch,
  History,
  Info,
  Layers,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";
import ErrorMessage from "./ErrorMessage.jsx";
import LoadingState from "./LoadingState.jsx";
import ModuleStatusBadge, { RiskLevelBadge } from "./ModuleStatusBadge.jsx";
import SectionCard from "./SectionCard.jsx";
import { getScanOverview } from "../services/api.js";

const SEVERITY_CLS = {
  high: "border-rose-500/40 bg-rose-500/10 text-rose-200",
  medium: "border-amber-500/40 bg-amber-500/10 text-amber-200",
  low: "border-sky-500/40 bg-sky-500/10 text-sky-200",
  info: "border-tm-border bg-tm-elevated text-tm-muted",
};

const PRIORITY_CLS = {
  high: "text-rose-300",
  medium: "text-amber-300",
  low: "text-tm-muted",
};

function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

function formatBytes(n) {
  if (n === null || n === undefined) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function humanize(value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return String(value).replace(/_/g, " ");
}

function Section({ title, icon: Icon, count, defaultOpen = false, children }) {
  return (
    <details open={defaultOpen} className="group rounded-lg border border-tm-border bg-tm-bg/40">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-3.5 py-2.5 text-sm font-medium text-tm-text">
        <span className="flex items-center gap-2">
          <Icon aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
          {title}
          {count !== undefined && (
            <span className="rounded-md bg-tm-elevated px-1.5 py-0.5 text-[11px] font-semibold text-tm-muted tabular-nums">{count}</span>
          )}
        </span>
        <ChevronDown aria-hidden="true" className="h-4 w-4 text-tm-muted transition group-open:rotate-180" />
      </summary>
      <div className="border-t border-tm-border px-3.5 py-3">{children}</div>
    </details>
  );
}

function Refs({ ids, label }) {
  if (!ids || ids.length === 0) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <span className="text-tm-muted">{label}:</span>
      {ids.map((id) => (
        <code key={id} className="rounded bg-tm-elevated px-1 py-0.5 text-[10px] text-tm-text">
          {id}
        </code>
      ))}
    </span>
  );
}

function ModuleCard({ m }) {
  return (
    <li className={`rounded-lg border p-3 ${m.applicable ? "border-tm-border bg-tm-bg/60" : "border-tm-border/60 bg-transparent"}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="text-xs font-semibold text-tm-text">
          {m.label} <span className="font-normal text-tm-muted">· {m.phase}</span>
        </p>
        <ModuleStatusBadge status={m.status} />
      </div>
      {m.headline && <p className="mt-1.5 line-clamp-2 text-xs text-tm-text">{m.headline}</p>}
      {m.status_note && <p className="mt-1 text-[11px] text-tm-muted">{m.status_note}</p>}
      <div className="mt-1.5 flex flex-wrap gap-1.5 text-[10px]">
        {m.stale && <span className="rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 text-amber-200">Out of date</span>}
        {m.from_previous_run && (
          <span className="rounded border border-tm-border bg-tm-elevated px-1.5 py-0.5 text-tm-muted">Showing previous run</span>
        )}
        {m.run_count > 1 && <span className="text-tm-muted">{m.run_count} stored results</span>}
      </div>
    </li>
  );
}

function FindingsBlock({ m }) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <p className="font-medium text-tm-text">
          {m.label} <ModuleStatusBadge status={m.status} />
        </p>
        <p className="text-[11px] text-tm-muted">
          {m.source_id && (
            <>
              Source <code className="text-tm-text">{m.source_collection}</code> · <code className="text-tm-text">{m.source_id}</code> ·{" "}
              {formatTime(m.completed_at)}
            </>
          )}
        </p>
      </div>
      {m.headline && <p className="text-xs text-tm-text">{m.headline}</p>}
      {m.metrics.length > 0 && (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
          {m.metrics.map((x) => (
            <div key={x.label} className="min-w-0">
              <dt className="text-[10px] uppercase tracking-wide text-tm-muted">{x.label}</dt>
              <dd className="truncate text-tm-text">{humanize(x.value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {m.findings.length > 0 ? (
        <ul className="space-y-1.5">
          {m.findings.map((f, i) => (
            <li key={`${f.finding_id || "f"}-${i}`} className="rounded-md border border-tm-border bg-tm-bg/60 p-2 text-xs">
              <p className="flex flex-wrap items-center gap-2">
                {f.severity && (
                  <span className={`rounded border px-1.5 py-0.5 text-[10px] uppercase ${SEVERITY_CLS[f.severity]}`}>{f.severity}</span>
                )}
                <span className="font-medium text-tm-text">{f.title}</span>
                {f.page_number && <span className="text-tm-muted">· page {f.page_number}</span>}
              </p>
              {f.description && <p className="mt-1 text-[11px] text-tm-muted">{f.description}</p>}
              <p className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px]">
                <Refs ids={f.finding_id ? [f.finding_id] : []} label="Finding" />
                <Refs ids={f.evidence_id ? [f.evidence_id] : []} label="Evidence" />
                <Refs ids={f.source_run_id ? [f.source_run_id] : []} label="Run" />
              </p>
            </li>
          ))}
        </ul>
      ) : (
        m.source_id && <p className="text-[11px] text-tm-muted">No findings to highlight from this result.</p>
      )}
      {m.finding_total > m.findings.length && (
        <p className="text-[11px] text-tm-muted">
          Showing {m.findings.length} of {m.finding_total}. The detailed report below lists every finding.
        </p>
      )}
      {m.notes.length > 0 && (
        <ul className="space-y-0.5 text-[11px] text-tm-muted">
          {m.notes.map((n) => (
            <li key={n}>• {n}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function UnifiedScanOverview({ scanId }) {
  const [data, setData] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    if (!scanId) return;
    setIsLoading(true);
    setError(null);
    try {
      setData(await getScanOverview(scanId));
    } catch (err) {
      setError(err.message || "Unable to load the unified overview.");
    } finally {
      setIsLoading(false);
    }
  }, [scanId]);

  useEffect(() => {
    load();
  }, [load]);

  const withResults = data ? data.modules.filter((m) => m.source_id) : [];
  const risk = data?.risk;
  const file = data?.file;

  return (
    <SectionCard
      title="Unified Intelligence Overview"
      subtitle="Phase 14 · stored results from every analysis module, with their original evidence references"
      action={
        <button
          type="button"
          onClick={load}
          disabled={isLoading}
          className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-3 py-1.5 text-xs font-medium text-tm-text transition hover:bg-tm-bg disabled:opacity-50"
        >
          <RefreshCw aria-hidden="true" className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      }
    >
      {isLoading && !data ? (
        <LoadingState message="Combining stored analysis results..." />
      ) : error ? (
        <ErrorMessage title="Unified overview unavailable" message={error} onRetry={load} />
      ) : !data ? null : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="flex items-center gap-2 text-sm text-tm-text">
              <Layers aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
              {data.completeness.label}
            </p>
            <div className="flex flex-wrap items-center gap-2 text-xs text-tm-muted">
              <span>Phase 11 risk:</span>
              <RiskLevelBadge level={risk?.risk_level} score={risk?.risk_score} />
              {risk?.confidence_level && <span>· confidence {risk.confidence_level}</span>}
            </div>
          </div>

          {file && (
            <p className="flex flex-wrap gap-x-4 gap-y-1 rounded-lg border border-tm-border bg-tm-bg/40 px-3 py-2 text-[11px] text-tm-muted">
              <span>
                File: <span className="text-tm-text">{file.original_filename || "—"}</span>
              </span>
              <span>{file.detected_content_type || file.extension || "—"}</span>
              <span>{formatBytes(file.size_bytes)}</span>
              {file.sha256 && (
                <span>
                  SHA-256 <code className="text-tm-text">{file.sha256.slice(0, 16)}…</code>
                </span>
              )}
              <span>Uploaded {formatTime(file.created_at)}</span>
            </p>
          )}

          <ul className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
            {data.modules.map((m) => (
              <ModuleCard key={m.module} m={m} />
            ))}
          </ul>

          <div className="space-y-2.5">
            <Section title="Risk assessment and confidence" icon={ShieldAlert} defaultOpen={Boolean(risk)}>
              {risk ? (
                <div className="space-y-3 text-xs">
                  <div className="flex flex-wrap items-center gap-2">
                    <RiskLevelBadge level={risk.risk_level} score={risk.risk_score} />
                    {risk.confidence_score !== null && (
                      <span className="text-tm-muted">
                        Confidence {risk.confidence_level} ({risk.confidence_score}/100)
                      </span>
                    )}
                    <span className="text-tm-muted">
                      · {formatTime(risk.generated_at)} · {risk.methodology_version}
                    </span>
                  </div>
                  {risk.stale_note && (
                    <p className="flex items-start gap-2 rounded-md border border-amber-500/30 bg-amber-500/5 p-2 text-amber-200">
                      <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      {risk.stale_note}
                    </p>
                  )}
                  {risk.summary && <p className="text-tm-text">{risk.summary}</p>}
                  {risk.score_label && <p className="text-[11px] text-tm-muted">{risk.score_label}</p>}
                  {risk.drivers.length > 0 && (
                    <div>
                      <p className="mb-1.5 font-medium text-tm-text">Risk drivers</p>
                      <ol className="space-y-1.5">
                        {risk.drivers.map((d) => (
                          <li key={`${d.rank}-${d.category}`} className="rounded-md border border-tm-border bg-tm-bg/60 p-2">
                            <p className="flex flex-wrap items-center gap-2">
                              <span className="font-semibold text-tm-text">#{d.rank}</span>
                              {d.severity && (
                                <span className={`rounded border px-1.5 py-0.5 text-[10px] uppercase ${SEVERITY_CLS[d.severity] || SEVERITY_CLS.info}`}>
                                  {d.severity}
                                </span>
                              )}
                              <span className="text-tm-text">{d.detected}</span>
                              <span className="text-tm-muted">
                                · {d.module_label} · {d.reliability} reliability
                              </span>
                            </p>
                            {d.why_it_matters && <p className="mt-1 text-[11px] text-tm-muted">{d.why_it_matters}</p>}
                            <p className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px]">
                              <Refs ids={d.finding_ids} label="Findings" />
                              <Refs ids={d.evidence_ids} label="Evidence" />
                              {d.pages.length > 0 && <span className="text-tm-muted">Pages {d.pages.join(", ")}</span>}
                            </p>
                          </li>
                        ))}
                      </ol>
                    </div>
                  )}
                  {risk.recommendations.length > 0 && (
                    <div>
                      <p className="mb-1.5 font-medium text-tm-text">Recommendations</p>
                      <ul className="space-y-1.5">
                        {risk.recommendations.map((r, i) => (
                          <li key={`${r.action}-${i}`} className="rounded-md border border-tm-border bg-tm-bg/60 p-2">
                            <p>
                              <span className={`mr-1.5 text-[10px] font-semibold uppercase ${PRIORITY_CLS[r.priority] || "text-tm-muted"}`}>
                                {r.priority}
                              </span>
                              <span className="text-tm-text">{r.action}</span>
                            </p>
                            {r.rationale && <p className="mt-0.5 text-[11px] text-tm-muted">{r.rationale}</p>}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {risk.notice && <p className="text-[11px] italic text-tm-muted">{risk.notice}</p>}
                </div>
              ) : (
                <p className="text-xs text-tm-muted">
                  {data.modules.find((m) => m.module === "risk_assessment")?.status_note ||
                    "No risk assessment is stored for this scan."}{" "}
                  Use the Risk Assessment section below to generate one. Until then the scan is not assessed, not low risk.
                </p>
              )}
            </Section>

            <Section title="Findings by module" icon={FileSearch} count={withResults.length}>
              {withResults.length > 0 ? (
                <div className="space-y-4 divide-y divide-tm-border">
                  {withResults.map((m) => (
                    <div key={m.module} className="pt-3 first:pt-0">
                      <FindingsBlock m={m} />
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-tm-muted">No module has stored results for this scan yet.</p>
              )}
            </Section>

            {data.knowledge_references.length > 0 && (
              <Section title="Knowledge base references" icon={BookOpen} count={data.knowledge_references.length}>
                <ul className="space-y-1.5 text-xs">
                  {data.knowledge_references.map((r) => (
                    <li key={r.citation_id} className="rounded-md border border-tm-border bg-tm-bg/60 p-2">
                      <p className="text-tm-text">
                        <code className="mr-1.5 text-[10px]">{r.citation_id}</code>
                        {r.source_title || "Untitled source"}
                        {r.section && <span className="text-tm-muted"> · {r.section}</span>}
                        {r.page_start && (
                          <span className="text-tm-muted">
                            {" "}
                            · p. {r.page_start}
                            {r.page_end && r.page_end !== r.page_start ? `–${r.page_end}` : ""}
                          </span>
                        )}
                      </p>
                      <p className="mt-1 flex flex-wrap gap-x-3 text-[10px] text-tm-muted">
                        <span>Relevance {r.relevance_score.toFixed(2)} (keyword match, not a confidence)</span>
                        <Refs ids={r.retrieved_for} label="Retrieved for" />
                      </p>
                    </li>
                  ))}
                </ul>
              </Section>
            )}

            <Section title="Missing evidence and limitations" icon={ClipboardList} count={data.missing_evidence.length}>
              <div className="space-y-3 text-xs">
                {data.missing_evidence.length > 0 ? (
                  <ul className="space-y-1">
                    {data.missing_evidence.map((item, i) => (
                      <li key={`${item.module}-${i}`} className="flex flex-wrap items-start gap-2">
                        <span className="font-medium text-tm-text">{item.label}</span>
                        {item.status && <span className="text-tm-muted">({humanize(item.status)})</span>}
                        <span className="text-tm-muted">{item.reason}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-tm-muted">Every applicable module has a current result.</p>
                )}
                <ul className="space-y-0.5 border-t border-tm-border pt-2 text-[11px] text-tm-muted">
                  {[...data.limitations, ...(risk?.limitations || [])].map((l) => (
                    <li key={l}>• {l}</li>
                  ))}
                </ul>
              </div>
            </Section>

            <Section title="Analysis history" icon={History} count={data.history.reduce((n, h) => n + h.count, 0)}>
              {data.history.length > 0 ? (
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {data.history.map((h) => (
                    <div key={h.module} className="rounded-md border border-tm-border bg-tm-bg/60 p-2 text-xs">
                      <p className="font-medium text-tm-text">
                        {h.label} <span className="font-normal text-tm-muted">· {h.count} stored</span>
                      </p>
                      <ul className="mt-1 space-y-0.5 text-[11px] text-tm-muted">
                        {h.items.map((it) => (
                          <li key={it.id} className="flex flex-wrap gap-x-2">
                            <span>{formatTime(it.created_at)}</span>
                            <code className="text-[10px] text-tm-text">{it.id}</code>
                            {it.summary && <span>{humanize(it.summary)}</span>}
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-tm-muted">No analysis has been stored for this scan yet.</p>
              )}
            </Section>
          </div>

          <ul className="space-y-1">
            {data.notices.map((n) => (
              <li key={n} className="flex items-start gap-2 text-[11px] text-tm-muted">
                <Info aria-hidden="true" className="mt-0.5 h-3 w-3 shrink-0" />
                {n}
              </li>
            ))}
          </ul>
          <p className="text-[11px] text-tm-muted">The detailed reports from each module follow below.</p>
        </div>
      )}
    </SectionCard>
  );
}
