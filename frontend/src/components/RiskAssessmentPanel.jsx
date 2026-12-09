import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ClipboardCheck,
  Gauge,
  History,
  Layers,
  ListChecks,
  RefreshCw,
  Scale,
  ShieldAlert,
  ShieldQuestion,
} from "lucide-react";
import EmptyState from "./EmptyState.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import LoadingState from "./LoadingState.jsx";
import SectionCard from "./SectionCard.jsx";
import {
  generateRiskAssessment,
  getRiskAssessment,
  getRiskAssessmentById,
} from "../services/api.js";

const LEVEL_THEME = {
  Low: { cls: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200", bar: "bg-emerald-400" },
  Moderate: { cls: "border-amber-500/40 bg-amber-500/10 text-amber-200", bar: "bg-amber-400" },
  High: { cls: "border-orange-500/45 bg-orange-500/10 text-orange-200", bar: "bg-orange-400" },
  Critical: { cls: "border-rose-500/45 bg-rose-500/10 text-rose-200", bar: "bg-rose-400" },
  "Insufficient Evidence": { cls: "border-sky-500/40 bg-sky-500/10 text-sky-200", bar: "bg-sky-400" },
};

const SEVERITY_CLS = {
  high: "border-rose-500/40 bg-rose-500/10 text-rose-300",
  medium: "border-amber-500/40 bg-amber-500/10 text-amber-300",
  low: "border-sky-500/40 bg-sky-500/10 text-sky-300",
  info: "border-tm-border bg-tm-elevated text-tm-muted",
};

const RELIABILITY_CLS = {
  high: "border-emerald-500/35 text-emerald-300",
  moderate: "border-sky-500/35 text-sky-300",
  low: "border-tm-border text-tm-muted",
};

const PRIORITY_CLS = {
  high: "border-rose-500/40 bg-rose-500/10 text-rose-300",
  medium: "border-amber-500/40 bg-amber-500/10 text-amber-300",
  low: "border-tm-border bg-tm-elevated text-tm-muted",
};

const BANDS = [
  { level: "Low", from: 0, to: 25 },
  { level: "Moderate", from: 25, to: 50 },
  { level: "High", from: 50, to: 75 },
  { level: "Critical", from: 75, to: 100 },
];

function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

function Pill({ className = "", title, children }) {
  return (
    <span
      title={title}
      className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${className}`}
    >
      {children}
    </span>
  );
}

function SubHeading({ Icon, children }) {
  return (
    <h4 className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-tm-muted">
      <Icon aria-hidden="true" className="h-3.5 w-3.5" />
      {children}
    </h4>
  );
}

function ScoreCard({ a }) {
  const theme = LEVEL_THEME[a.risk_level] || LEVEL_THEME["Insufficient Evidence"];
  const insufficient = a.risk_score === null || a.risk_score === undefined;
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
      <div className={`rounded-xl border p-4 ${theme.cls}`}>
        <p className="text-[11px] uppercase tracking-wide opacity-80">Risk classification</p>
        <p className="mt-1 text-2xl font-semibold">{a.risk_level}</p>
        <p className="mt-1 text-3xl font-bold tabular-nums">
          {insufficient ? "—" : a.risk_score}
          {!insufficient && <span className="text-base font-medium opacity-70"> / 100</span>}
        </p>
        <div className="mt-3 flex h-1.5 overflow-hidden rounded-full bg-tm-bg" aria-hidden="true">
          {BANDS.map((b) => (
            <div key={b.level} style={{ width: `${b.to - b.from}%` }} className="relative border-r border-tm-card last:border-r-0">
              {!insufficient && a.risk_score >= b.from && (
                <div
                  className={`h-full ${theme.bar}`}
                  style={{ width: `${Math.min(100, ((Math.min(a.risk_score, b.to) - b.from) / (b.to - b.from)) * 100)}%` }}
                />
              )}
            </div>
          ))}
        </div>
        <p className="mt-1 flex justify-between text-[10px] opacity-70">
          <span>Low 0–24</span><span>Moderate 25–49</span><span>High 50–74</span><span>Critical 75+</span>
        </p>
        <p className="mt-2 text-[11px] opacity-80">{a.score_label}</p>
      </div>

      <div className="rounded-xl border border-tm-border bg-tm-bg/60 p-4">
        <p className="text-[11px] uppercase tracking-wide text-tm-muted">Evidence confidence (separate from risk)</p>
        <p className="mt-1 text-xl font-semibold text-tm-text">
          {a.confidence.level} <span className="text-sm font-normal text-tm-muted">{a.confidence.score}/100</span>
        </p>
        <ul className="mt-2 space-y-1.5">
          {a.confidence.components.map((c) => (
            <li key={c.name} className="text-[11px] text-tm-muted">
              <div className="flex justify-between text-tm-text/90">
                <span>{c.name}</span>
                <span className="tabular-nums">{c.points}/{c.max}</span>
              </div>
              <div className="mt-0.5 h-1 rounded-full bg-tm-elevated">
                <div className="h-1 rounded-full bg-tm-purple-light" style={{ width: `${(c.points / c.max) * 100}%` }} />
              </div>
              <p className="mt-0.5">{c.basis}</p>
            </li>
          ))}
        </ul>
      </div>

      <div className="rounded-xl border border-tm-border bg-tm-bg/60 p-4 text-[11px] text-tm-muted">
        <p className="uppercase tracking-wide">Score breakdown ({a.methodology_version})</p>
        <dl className="mt-2 space-y-1 text-tm-text/90">
          <div className="flex justify-between"><dt>Independent evidence families</dt><dd className="tabular-nums">{a.score_breakdown.family_points}</dd></div>
          <div className="flex justify-between"><dt>Corroboration</dt><dd className="tabular-nums">+{a.score_breakdown.corroboration_points}</dd></div>
          <div className="flex justify-between"><dt>Bounded total</dt><dd className="tabular-nums">{a.score_breakdown.bounded_total}</dd></div>
          <div className="flex justify-between font-semibold"><dt>Final</dt><dd className="tabular-nums">{a.score_breakdown.final_score ?? "—"}</dd></div>
        </dl>
        {a.score_breakdown.gates_applied.map((g) => (
          <p key={g.gate} className="mt-2 rounded-md border border-amber-500/25 bg-amber-500/5 p-2 text-amber-200">
            Capped {g.capped_from} → {g.capped_to}: {g.reason}
          </p>
        ))}
        {a.insufficiency_reasons.map((r) => (
          <p key={r} className="mt-2 rounded-md border border-sky-500/25 bg-sky-500/5 p-2 text-sky-200">{r}</p>
        ))}
      </div>
    </div>
  );
}

function ReliabilityOverview({ a }) {
  const o = a.reliability_overview;
  const stats = [
    ["Independent families", o.independent_families],
    ["Contributing", o.contributing_families],
    ["Direct technical findings", o.direct_technical_findings],
    ["Derived indicators", o.derived_indicator_findings],
    ["Duplicate copies collapsed", o.duplicate_copies_collapsed],
  ];
  return (
    <section>
      <SubHeading Icon={Layers}>Evidence reliability</SubHeading>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
        {stats.map(([label, value]) => (
          <div key={label} className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
            <p className="text-lg font-semibold tabular-nums text-tm-text">{value}</p>
            <p className="text-[11px] text-tm-muted">{label}</p>
          </div>
        ))}
      </div>
      <p className="mt-2 text-[11px] text-tm-muted">
        Families by reliability: high {o.families_by_reliability.high ?? 0} · moderate {o.families_by_reliability.moderate ?? 0} · low{" "}
        {o.families_by_reliability.low ?? 0}
      </p>
      {(a.corroboration.length > 0 || a.conflicts.length > 0) && (
        <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
          <div>
            <p className="mb-1 text-[11px] font-semibold text-tm-text">Corroborating signals</p>
            {a.corroboration.length === 0 ? (
              <p className="text-[11px] text-tm-muted">None.</p>
            ) : (
              <ul className="space-y-1 text-[11px] text-tm-muted">
                {a.corroboration.map((c) => (
                  <li key={c.families.join("|")}>
                    <span className="text-tm-text">{c.families.join(" ↔ ")}</span> · {c.link_strength} · +{c.points_awarded} ({c.note})
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div>
            <p className="mb-1 text-[11px] font-semibold text-tm-text">Conflicting / qualifying signals</p>
            {a.conflicts.length === 0 ? (
              <p className="text-[11px] text-tm-muted">None.</p>
            ) : (
              <ul className="space-y-1 text-[11px] text-tm-muted">
                {a.conflicts.map((c) => (
                  <li key={c.conflict_id}>
                    <span className="text-amber-200">{c.description}</span> — {c.effect}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

function Drivers({ drivers }) {
  return (
    <section>
      <SubHeading Icon={Gauge}>Top risk drivers</SubHeading>
      {drivers.length === 0 ? (
        <p className="text-xs text-tm-muted">No indicator contributed to the risk index.</p>
      ) : (
        <ol className="space-y-2">
          {drivers.map((d) => (
            <li key={d.family_id} className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs text-tm-purple-light">#{d.rank}</span>
                <span className="text-xs font-semibold text-tm-text">{d.detected}</span>
                <Pill className={SEVERITY_CLS[d.severity]}>{d.severity}</Pill>
                <Pill className={`bg-tm-bg ${RELIABILITY_CLS[d.reliability]}`} title={d.reliability_basis}>
                  {d.reliability} reliability
                </Pill>
                <span className="text-[11px] text-tm-muted">{d.module_label}</span>
              </div>
              <p className="mt-1.5 text-xs text-tm-text/90">{d.why_it_matters}</p>
              <p className="mt-1 text-[11px] text-tm-muted">
                <strong>Contribution:</strong> {d.contribution}
                {d.share_of_points !== null && d.share_of_points !== undefined && ` (${Math.round(d.share_of_points * 100)}% of indicator points)`}
              </p>
              <details className="mt-1">
                <summary className="cursor-pointer text-[11px] text-tm-muted">Supporting evidence & limitations</summary>
                <div className="mt-1 space-y-1 text-[11px] text-tm-muted">
                  <p><strong>Reliability:</strong> {d.reliability_basis}</p>
                  {d.limitations && <p><strong>Limitations:</strong> {d.limitations}</p>}
                  {d.pages.length > 0 && <p><strong>Pages:</strong> {d.pages.join(", ")}</p>}
                  <p className="break-words font-mono">Findings: {d.finding_ids.join(", ")}</p>
                  {d.source_run_id && <p className="font-mono">Source run: {d.source_run_id}</p>}
                </div>
              </details>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function Recommendations({ recs }) {
  return (
    <section>
      <SubHeading Icon={ListChecks}>Investigation recommendations</SubHeading>
      <ul className="space-y-1.5">
        {recs.map((r) => (
          <li key={r.recommendation_id} className="flex gap-2 rounded-lg border border-tm-border bg-tm-bg/60 p-2.5">
            <Pill className={PRIORITY_CLS[r.priority]}>{r.priority}</Pill>
            <div className="min-w-0">
              <p className="text-xs text-tm-text">{r.action}</p>
              <p className="mt-0.5 text-[11px] text-tm-muted">
                {r.rationale}
                {(r.finding_ids.length > 0 || r.correlation_ids.length > 0) && (
                  <span className="font-mono"> · {[...r.finding_ids.slice(0, 6), ...r.correlation_ids.slice(0, 4)].join(", ")}
                    {r.finding_ids.length > 6 ? " …" : ""}
                  </span>
                )}
              </p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Caveats({ a }) {
  return (
    <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
      <div>
        <SubHeading Icon={ShieldQuestion}>Missing evidence</SubHeading>
        {a.missing_evidence.length === 0 ? (
          <p className="text-xs text-tm-muted">All applicable evidence sources are available.</p>
        ) : (
          <ul className="space-y-1 text-[11px] text-tm-muted">
            {a.missing_evidence.map((m, i) => (
              <li key={i}>
                <span className="text-tm-text">{m.item}</span> — {m.status}. {m.impact}
              </li>
            ))}
          </ul>
        )}
        {a.malformed_evidence.length > 0 && (
          <p className="mt-2 text-[11px] text-amber-200">
            {a.malformed_evidence.length} malformed finding(s) were excluded from scoring.
          </p>
        )}
      </div>
      <div>
        <SubHeading Icon={AlertTriangle}>Limitations</SubHeading>
        <ul className="list-disc space-y-1 pl-4 text-[11px] text-tm-muted">
          {a.limitations.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      </div>
    </section>
  );
}

export default function RiskAssessmentPanel({ scanId, onReportGenerated }) {
  const [data, setData] = useState(null);
  const [assessment, setAssessment] = useState(null);
  const [reused, setReused] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isSwitching, setIsSwitching] = useState(false);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);

  const load = useCallback(async () => {
    if (!scanId) return;
    setIsLoading(true);
    setError(null);
    try {
      const payload = await getRiskAssessment(scanId);
      setData(payload);
      setAssessment(payload.assessment);
    } catch (err) {
      setError(err.message || "Unable to load the risk assessment.");
    } finally {
      setIsLoading(false);
    }
  }, [scanId]);

  useEffect(() => {
    load();
  }, [load]);

  const handleGenerate = async () => {
    if (isGenerating) return;
    setIsGenerating(true);
    setActionError(null);
    try {
      const generated = await generateRiskAssessment(scanId);
      setReused(Boolean(generated.reused_existing));
      setAssessment(generated);
      setData(await getRiskAssessment(scanId));
      onReportGenerated?.();
    } catch (err) {
      setActionError(
        err.status === 409
          ? "No completed forensic analysis yet. Run document forensics, image forensics or text detection first."
          : err.message || "Risk assessment failed."
      );
    } finally {
      setIsGenerating(false);
    }
  };

  const handleSelect = async (assessmentId) => {
    if (!assessmentId || assessmentId === assessment?.assessment_id) return;
    setIsSwitching(true);
    setActionError(null);
    setReused(false);
    try {
      setAssessment(await getRiskAssessmentById(scanId, assessmentId));
    } catch (err) {
      setActionError(err.message || "Unable to load the selected assessment.");
    } finally {
      setIsSwitching(false);
    }
  };

  const history = data?.history || [];
  const isLatest = assessment && history[0]?.assessment_id === assessment.assessment_id;

  return (
    <SectionCard
      title="Risk Assessment"
      subtitle="Phase 11 · deterministic, explainable risk index from the unified intelligence report · not a fraud probability"
      action={
        !isLoading &&
        !error && (
          <button
            type="button"
            onClick={handleGenerate}
            disabled={isGenerating}
            className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3.5 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25 disabled:opacity-50"
          >
            <RefreshCw aria-hidden="true" className={`h-3.5 w-3.5 ${isGenerating ? "animate-spin" : ""}`} />
            {isGenerating ? "Assessing…" : assessment ? "Reassess" : "Assess Risk"}
          </button>
        )
      }
    >
      {isLoading ? (
        <LoadingState message="Loading risk assessment..." />
      ) : error ? (
        <ErrorMessage title="Error loading risk assessment" message={error} onRetry={load} />
      ) : (
        <div className="space-y-5">
          {actionError && <ErrorMessage title="Assessment failed" message={actionError} onRetry={handleGenerate} />}
          {!assessment ? (
            <EmptyState
              icon={Scale}
              title="No risk assessment yet"
              description="Assess Risk scores the current unified intelligence report (generating it if needed) with the documented methodology. Source analysis results are only read."
            />
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-tm-border bg-tm-bg/40 px-3 py-2 text-[11px] text-tm-muted">
                <span className="flex flex-wrap items-center gap-2">
                  {assessment.risk_level === "Insufficient Evidence" ? (
                    <ShieldQuestion aria-hidden="true" className="h-3.5 w-3.5 text-sky-300" />
                  ) : (
                    <ShieldAlert aria-hidden="true" className="h-3.5 w-3.5 text-tm-purple-light" />
                  )}
                  {isLatest ? "Latest assessment" : "Historical assessment"} · {formatTime(assessment.generated_at)} · report{" "}
                  <span className="font-mono">{assessment.source_report_id.slice(0, 8)}…</span>
                  {isLatest && data && !data.is_current && (
                    <span className="text-amber-200">· a newer intelligence report exists — reassess to update</span>
                  )}
                  {reused && isLatest && <span className="text-tm-text">· inputs unchanged — existing assessment reused</span>}
                </span>
                {history.length > 0 && (
                  <label className="flex items-center gap-1.5">
                    <History aria-hidden="true" className="h-3.5 w-3.5" />
                    <span className="sr-only">Assessment history</span>
                    <select
                      value={assessment.assessment_id}
                      disabled={isSwitching}
                      onChange={(e) => handleSelect(e.target.value)}
                      className="rounded-md border border-tm-border bg-tm-bg px-2 py-1 text-[11px] text-tm-text"
                    >
                      {history.map((h, i) => (
                        <option key={h.assessment_id} value={h.assessment_id}>
                          {i === 0 ? "Latest · " : ""}
                          {formatTime(h.generated_at)} · {h.risk_level}
                          {h.risk_score !== null && h.risk_score !== undefined ? ` ${h.risk_score}` : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>

              {isSwitching ? (
                <LoadingState message="Loading historical assessment..." />
              ) : (
                <>
                  <p className="text-sm text-tm-text">{assessment.summary}</p>
                  <ScoreCard a={assessment} />
                  <ReliabilityOverview a={assessment} />
                  <Drivers drivers={assessment.drivers} />
                  <Recommendations recs={assessment.recommendations} />
                  <Caveats a={assessment} />
                  <p className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5 text-[11px] text-amber-200">
                    <ClipboardCheck aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    {assessment.notice}
                  </p>
                </>
              )}
            </>
          )}
        </div>
      )}
    </SectionCard>
  );
}
