import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  BrainCircuit,
  CheckCircle2,
  Clock,
  FileSearch,
  GitBranch,
  HelpCircle,
  History,
  Link2,
  RefreshCw,
  ShieldQuestion,
  Sparkles,
} from "lucide-react";
import EmptyState from "./EmptyState.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import LoadingState from "./LoadingState.jsx";
import SectionCard from "./SectionCard.jsx";
import {
  generateIntelligenceReport,
  getIntelligenceReport,
  getIntelligenceReportById,
} from "../services/api.js";

const SEVERITY_STYLES = {
  high: "border-rose-500/40 bg-rose-500/10 text-rose-300",
  medium: "border-amber-500/40 bg-amber-500/10 text-amber-300",
  low: "border-sky-500/40 bg-sky-500/10 text-sky-300",
  info: "border-tm-border bg-tm-elevated text-tm-muted",
};

const STATUS_STYLES = {
  completed: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  complete: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  partial: "border-amber-500/35 bg-amber-500/10 text-amber-300",
  pending: "border-tm-purple/40 bg-tm-purple/10 text-tm-purple-light",
  missing: "border-tm-border bg-tm-elevated text-tm-muted",
  not_analyzed: "border-tm-border bg-tm-elevated text-tm-muted",
  failed: "border-rose-500/35 bg-rose-500/10 text-rose-300",
  not_applicable: "border-tm-border bg-tm-bg text-tm-muted/70",
  verified: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  mismatch: "border-rose-500/35 bg-rose-500/10 text-rose-300",
  not_verifiable: "border-tm-border bg-tm-elevated text-tm-muted",
};

const STATEMENT_STYLES = {
  direct_observation: { label: "Observed", cls: "border-emerald-500/30 text-emerald-300" },
  rule_based_interpretation: { label: "Rule-based", cls: "border-sky-500/30 text-sky-300" },
  model_output: { label: "Model output", cls: "border-tm-purple/40 text-tm-purple-light" },
  correlated_evidence: { label: "Correlated", cls: "border-amber-500/30 text-amber-300" },
  external_context: { label: "External context", cls: "border-tm-border text-tm-muted" },
  status: { label: "Status", cls: "border-tm-border text-tm-muted" },
};

const STRENGTH_STYLES = {
  strong: "border-emerald-500/35 bg-emerald-500/10 text-emerald-300",
  moderate: "border-sky-500/35 bg-sky-500/10 text-sky-300",
  weak: "border-tm-border bg-tm-elevated text-tm-muted",
};

const MODULE_SECTIONS = [
  { key: "document_forensics", module: "document_forensics", title: "B. Document Forensic Findings" },
  { key: "text_detection", module: "ai_text_detection", title: "C. Text Detection Findings" },
  { key: "image_forensics", module: "image_forensics", title: "D. Image Forensic Findings" },
];

const TABS = [
  { id: "correlations", label: "E. Correlations", Icon: GitBranch },
  { id: "findings", label: "B–D. Findings", Icon: FileSearch },
  { id: "knowledge", label: "F. Knowledge", Icon: BookOpen },
  { id: "caveats", label: "G–I. Caveats", Icon: ShieldQuestion },
  { id: "timeline", label: "Timeline & Provenance", Icon: Clock },
];

function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function shortId(id) {
  return id ? `${String(id).slice(0, 8)}…` : "—";
}

function humanize(value) {
  return String(value || "").replaceAll("_", " ");
}

function Pill({ className = "", children, title }) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium whitespace-nowrap ${className}`}
    >
      {children}
    </span>
  );
}

function SeverityPill({ severity }) {
  return (
    <Pill className={SEVERITY_STYLES[severity] || SEVERITY_STYLES.info}>
      {severity || "info"}
    </Pill>
  );
}

function StatusPill({ status }) {
  return (
    <Pill className={STATUS_STYLES[status] || STATUS_STYLES.missing}>
      {humanize(status)}
    </Pill>
  );
}

function StatementPill({ type }) {
  const s = STATEMENT_STYLES[type] || STATEMENT_STYLES.status;
  return <Pill className={`bg-tm-bg ${s.cls}`}>{s.label}</Pill>;
}

function locationText(loc) {
  if (!loc) return null;
  const parts = [];
  if (loc.page_number !== null && loc.page_number !== undefined) parts.push(`Page ${loc.page_number}`);
  if (loc.segment_type) parts.push(`${loc.segment_type} ${loc.segment_index ?? ""}`.trim());
  if (loc.content_location) parts.push(loc.content_location);
  if (loc.region) {
    const r = loc.region;
    parts.push(`Region (${Math.round(r.x0)},${Math.round(r.y0)})–(${Math.round(r.x1)},${Math.round(r.y1)}) px`);
  }
  return parts.length ? parts.join(" · ") : null;
}

function ModuleStatusGrid({ modules }) {
  return (
    <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
      {modules.map((m) => {
        const c = m.severity_counts || {};
        return (
          <div
            key={m.module}
            className={`rounded-lg border border-tm-border p-3.5 ${m.applicable ? "bg-tm-bg/60" : "bg-tm-bg/30 opacity-70"}`}
          >
            <div className="flex items-start justify-between gap-2">
              <p className="text-xs font-semibold text-tm-text">{m.label}</p>
              <StatusPill status={m.status} />
            </div>
            {m.interpretation ? (
              <p className="mt-2 text-xs text-tm-text">
                “{m.interpretation}”
                <span className="ml-1 align-middle">
                  <StatementPill type={m.interpretation_statement_type} />
                </span>
              </p>
            ) : (
              <p className="mt-2 text-xs text-tm-muted">{m.note || "No results."}</p>
            )}
            {m.run_id && (
              <dl className="mt-2 space-y-0.5 text-[11px] text-tm-muted">
                <div>
                  Run <span className="font-mono text-tm-text">{shortId(m.run_id)}</span> ·{" "}
                  {formatTime(m.run_completed_at)}
                </div>
                <div>
                  {m.finding_count} finding(s): high {c.high ?? 0} · medium {c.medium ?? 0} · low{" "}
                  {c.low ?? 0} · info {c.info ?? 0}
                </div>
                {m.module_score !== null && m.module_score !== undefined && (
                  <div title={m.module_score_label || ""}>
                    Module score {m.module_score}{" "}
                    <span className="italic">({m.module_score_label})</span>
                  </div>
                )}
                {m.note && <div className="text-amber-300/90">{m.note}</div>}
              </dl>
            )}
          </div>
        );
      })}
    </div>
  );
}

function ExecutiveSummary({ summary }) {
  return (
    <div className="rounded-xl border border-tm-purple/30 bg-tm-purple/5 p-4">
      <p className="flex items-center gap-2 text-sm font-semibold text-tm-text">
        <Sparkles aria-hidden="true" className="h-4 w-4 text-tm-purple-light" />
        A. Executive Summary
      </p>
      <p className="mt-2 text-sm text-tm-text">{summary.headline}</p>
      <ul className="mt-3 space-y-1.5">
        {summary.statements.map((st, i) => (
          <li key={i} className="flex items-start gap-2 text-xs text-tm-muted">
            <StatementPill type={st.statement_type} />
            <span className="text-tm-text/90">{st.text}</span>
          </li>
        ))}
      </ul>
      <p className="mt-3 flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5 text-[11px] text-amber-200">
        <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        {summary.notice}
      </p>
    </div>
  );
}

function FindingChip({ id, findingIndex }) {
  const f = findingIndex[id];
  return (
    <span
      title={f ? `${f.module_label}: ${f.title}` : id}
      className="inline-flex items-center gap-1 rounded-md border border-tm-border bg-tm-elevated px-1.5 py-0.5 font-mono text-[11px] text-tm-text"
    >
      {id}
      {f && <span className={`h-1.5 w-1.5 rounded-full ${f.severity === "high" ? "bg-rose-400" : f.severity === "medium" ? "bg-amber-400" : f.severity === "low" ? "bg-sky-400" : "bg-tm-muted"}`} />}
    </span>
  );
}

function CorrelationsView({ report, findingIndex }) {
  const { correlations, insufficient_evidence: insufficient, rule_evaluations: rules } = report;
  return (
    <div className="space-y-4">
      {correlations.length === 0 ? (
        <EmptyState
          icon={Link2}
          title="No correlations"
          description="No rule's link condition (identical text, shared page, overlapping region or same analyzed file) was met. Findings are reported per module only."
        />
      ) : (
        correlations.map((c) => (
          <article key={c.correlation_id} className="rounded-lg border border-tm-border bg-tm-bg/60 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-semibold text-tm-purple-light">{c.correlation_id}</span>
              <h4 className="text-sm font-semibold text-tm-text">{c.rule_name}</h4>
              <Pill className={STRENGTH_STYLES[c.link_strength]} title={c.link_strength_basis}>
                {c.link_strength} link
              </Pill>
              <SeverityPill severity={c.severity} />
              <Pill className="border-tm-border bg-tm-elevated text-tm-muted">{humanize(c.scope)}</Pill>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-1.5">
              {c.linked_finding_ids.map((id, i) => (
                <span key={id} className="inline-flex items-center gap-1.5">
                  {i > 0 && <Link2 aria-hidden="true" className="h-3 w-3 text-tm-muted" />}
                  <FindingChip id={id} findingIndex={findingIndex} />
                </span>
              ))}
            </div>
            <p className="mt-3 text-xs text-tm-text">
              <strong className="text-tm-muted">Why linked: </strong>
              {c.why_linked}
            </p>
            <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[11px] text-tm-muted">
              {c.supporting_evidence.map((s, i) => (
                <li key={i} className="break-words">{s}</li>
              ))}
            </ul>
            <p className="mt-2 rounded-md border border-amber-500/25 bg-amber-500/5 p-2 text-[11px] text-amber-200">
              <strong>Cannot be concluded: </strong>
              {c.what_cannot_be_concluded}
            </p>
            <p className="mt-2 text-[11px] text-tm-muted">
              Severity basis: {c.severity_basis} · Strength basis: {c.link_strength_basis}
            </p>
          </article>
        ))
      )}
      {insufficient.length > 0 && (
        <details className="rounded-lg border border-tm-border bg-tm-bg/40 p-3">
          <summary className="cursor-pointer text-xs font-medium text-tm-text">
            {insufficient.length} potential link(s) not made — insufficient evidence
          </summary>
          <ul className="mt-2 space-y-1 text-[11px] text-tm-muted">
            {insufficient.map((i, idx) => (
              <li key={idx}>
                <span className="font-mono text-tm-text">{i.rule_id}</span>: {i.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
      <details className="rounded-lg border border-tm-border bg-tm-bg/40 p-3">
        <summary className="cursor-pointer text-xs font-medium text-tm-text">
          Correlation rules evaluated ({report.correlation_rules_version})
        </summary>
        <ul className="mt-2 space-y-1.5 text-[11px] text-tm-muted">
          {rules.map((r) => (
            <li key={r.rule_id}>
              <StatusPill status={r.outcome === "fired" ? "completed" : r.outcome === "insufficient_evidence" ? "partial" : "not_applicable"} />{" "}
              <span className="text-tm-text">{r.rule_name}</span> — {r.description} <em>({r.reason})</em>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

function FindingsView({ report }) {
  const [minSeverity, setMinSeverity] = useState("low");
  const rank = { info: 0, low: 1, medium: 2, high: 3 };
  return (
    <div className="space-y-5">
      <label className="flex items-center gap-2 text-xs text-tm-muted">
        Show
        <select
          value={minSeverity}
          onChange={(e) => setMinSeverity(e.target.value)}
          className="rounded-md border border-tm-border bg-tm-bg px-2 py-1 text-xs text-tm-text"
        >
          <option value="info">all findings</option>
          <option value="low">low severity and above</option>
          <option value="medium">medium and above</option>
          <option value="high">high only</option>
        </select>
      </label>
      {MODULE_SECTIONS.map(({ key, title, module }) => {
        const all = report.findings[key] || [];
        const visible = all.filter((f) => rank[f.severity] >= rank[minSeverity]);
        const summary = report.module_summaries.find((m) => m.module === module);
        return (
          <section key={key}>
            <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-tm-muted">
              {title} <span className="normal-case">({visible.length} of {all.length})</span>
            </h4>
            {all.length === 0 ? (
              <p className="rounded-lg border border-dashed border-tm-border p-3 text-xs text-tm-muted">
                {summary?.applicable === false
                  ? "Not applicable to this file type."
                  : summary?.note || "No findings from this module."}
              </p>
            ) : (
              <ul className="space-y-2">
                {visible.map((f) => (
                  <li key={f.finding_id} className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[11px] text-tm-purple-light">{f.finding_id}</span>
                      <SeverityPill severity={f.severity} />
                      <StatementPill type={f.statement_type} />
                      <span className="text-xs font-medium text-tm-text">{f.title}</span>
                    </div>
                    {locationText(f.location) && (
                      <p className="mt-1 text-[11px] text-tm-muted">{locationText(f.location)}</p>
                    )}
                    {f.observed_value && (
                      <p className="mt-1.5 break-words font-mono text-[11px] text-tm-text/80">
                        Observed: {f.observed_value}
                      </p>
                    )}
                    <details className="mt-1.5">
                      <summary className="cursor-pointer text-[11px] text-tm-muted">Explanation & provenance</summary>
                      <div className="mt-1.5 space-y-1 text-[11px] text-tm-muted">
                        {f.location?.excerpt && <p className="italic">“{f.location.excerpt}”</p>}
                        {f.interpretation && <p><strong>Interpretation: </strong>{f.interpretation}</p>}
                        {f.limitations && <p><strong>Limitations: </strong>{f.limitations}</p>}
                        <p><strong>Severity basis: </strong>{f.severity_basis}</p>
                        <p className="font-mono">
                          run {f.source_run_id}
                          {f.evidence_id ? ` · evidence ${f.evidence_id}` : ""}
                          {f.reference_id ? ` · ref ${f.reference_id}` : ""}
                        </p>
                      </div>
                    </details>
                  </li>
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}

function KnowledgeView({ knowledge }) {
  return (
    <div className="space-y-3">
      <p className="rounded-lg border border-tm-border bg-tm-bg/40 p-2.5 text-[11px] text-tm-muted">
        {knowledge.grounding_notice} Retrieval: {knowledge.retrieval_method} ({knowledge.retrieval_type}, keyword-based —
        not semantic or vector search).
      </p>
      {knowledge.references.length === 0 ? (
        <EmptyState
          icon={BookOpen}
          title={knowledge.status === "empty_corpus" ? "Knowledge Base is empty" : "No supporting references"}
          description={knowledge.message || "No references were retrieved for these findings."}
        />
      ) : (
        knowledge.references.map((ref) => (
          <article key={ref.citation_id} className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded-md bg-tm-purple/15 px-1.5 py-0.5 font-mono text-xs font-semibold text-tm-purple-light">
                {ref.citation_id}
              </span>
              <span className="text-xs font-semibold text-tm-text">{ref.source_title || ref.source_filename}</span>
              {ref.section && <span className="text-[11px] text-tm-muted">§ {ref.section}</span>}
              {ref.page_start && (
                <span className="text-[11px] text-tm-muted">
                  p. {ref.page_start}
                  {ref.page_end && ref.page_end !== ref.page_start ? `–${ref.page_end}` : ""}
                </span>
              )}
            </div>
            <blockquote className="mt-2 whitespace-pre-line border-l-2 border-tm-purple/40 pl-3 text-xs text-tm-text/90">
              {ref.content}
            </blockquote>
            <p className="mt-2 text-[11px] text-tm-muted">
              Retrieved for {ref.retrieved_for.map(humanize).join(", ")} · BM25 {ref.relevance_score.toFixed(3)} (keyword
              relevance, not a probability) · {ref.source_filename}
            </p>
          </article>
        ))
      )}
      {knowledge.citations.length > 0 && (
        <details className="rounded-lg border border-tm-border bg-tm-bg/40 p-3">
          <summary className="cursor-pointer text-xs font-medium text-tm-text">Source provenance</summary>
          <ul className="mt-2 space-y-1 text-[11px] text-tm-muted">
            {knowledge.citations.map((c) => (
              <li key={c.source_id}>
                {c.citation_ids.join(", ")} — {c.title || c.filename} (v{c.version}) ·{" "}
                <span className="font-mono">sha256 {c.sha256?.slice(0, 16)}…</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function CaveatsView({ report }) {
  return (
    <div className="space-y-5">
      <section>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-tm-muted">G. Alternative Benign Explanations</h4>
        {report.alternative_explanations.length === 0 ? (
          <p className="text-xs text-tm-muted">No findings at low severity or above.</p>
        ) : (
          <ul className="space-y-1.5">
            {report.alternative_explanations.map((a, i) => (
              <li key={i} className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5 text-xs text-tm-text/90">
                <span className="mr-1 font-mono text-[11px] text-tm-muted">
                  {a.applies_to.slice(0, 6).join(", ")}
                  {a.applies_to.length > 6 ? " …" : ""}
                </span>
                {a.explanation}
              </li>
            ))}
          </ul>
        )}
      </section>
      <section>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-tm-muted">H. Evidence Limitations</h4>
        <ul className="list-disc space-y-1 pl-5 text-xs text-tm-muted">
          {report.limitations.map((l, i) => (
            <li key={i}>
              <span className="text-tm-text/90">{l.text}</span>{" "}
              <span className="text-[11px]">({humanize(l.source)})</span>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-tm-muted">I. Unresolved Questions</h4>
        {report.unresolved_questions.length === 0 ? (
          <p className="text-xs text-tm-muted">No open questions were generated.</p>
        ) : (
          <ul className="space-y-1.5">
            {report.unresolved_questions.map((q, i) => (
              <li key={i} className="flex gap-2 rounded-lg border border-tm-border bg-tm-bg/60 p-2.5 text-xs">
                <HelpCircle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-tm-purple-light" />
                <div>
                  <p className="text-tm-text">{q.question}</p>
                  <p className="mt-0.5 text-[11px] text-tm-muted">{q.how_to_resolve}</p>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

function TimelineView({ report }) {
  const integ = report.integrity;
  return (
    <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
      <ol className="relative ml-2 space-y-4 border-l border-tm-border pl-5">
        {report.timeline.map((e, i) => (
          <li key={i} className="relative">
            <span className="absolute -left-[26px] top-1 h-2.5 w-2.5 rounded-full border border-tm-purple bg-tm-card" />
            <p className="text-xs font-medium text-tm-text">{e.event}</p>
            <p className="text-[11px] text-tm-muted">
              {formatTime(e.timestamp)}
              {e.run_id ? ` · run ${shortId(e.run_id)}` : ""}
            </p>
          </li>
        ))}
      </ol>
      <div className="space-y-3 text-[11px] text-tm-muted">
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
          <p className="mb-1.5 flex items-center gap-2 text-xs font-semibold text-tm-text">
            SHA-256 integrity <StatusPill status={integ.status} />
          </p>
          <p>{integ.note}</p>
          <p className="mt-1 break-all font-mono">intake {integ.intake_sha256 || "—"}</p>
          <p className="break-all font-mono">current {integ.current_sha256 || "—"}</p>
          {integ.run_hashes.map((h) => (
            <p key={h.module} className="break-all font-mono">
              {humanize(h.module)} run {shortId(h.run_id)}: {h.matches_intake ? "matches intake" : "DIFFERS"}
            </p>
          ))}
          {integ.analyzed_text_sha256 && (
            <p className="break-all font-mono">analyzed text {integ.analyzed_text_sha256}</p>
          )}
        </div>
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
          <p className="mb-1.5 text-xs font-semibold text-tm-text">Source analysis runs</p>
          {Object.entries(report.source_runs).map(([module, runId]) => (
            <p key={module} className="font-mono">
              {humanize(module)}: {runId || "—"}
            </p>
          ))}
          <p className="mt-1.5">
            Engine {report.engine_version} · rules {report.correlation_rules_version} · report{" "}
            <span className="font-mono">{report.report_id}</span>
          </p>
        </div>
        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
          <p className="mb-1.5 text-xs font-semibold text-tm-text">Statement types</p>
          {Object.entries(report.notices.statement_types).map(([type, text]) => (
            <p key={type} className="mb-1 flex items-start gap-2">
              <StatementPill type={type} /> <span>{text}</span>
            </p>
          ))}
        </div>
      </div>
    </div>
  );
}

export default function IntelligenceReportPanel({ scanId }) {
  const [data, setData] = useState(null);
  const [report, setReport] = useState(null);
  const [reusedNotice, setReusedNotice] = useState(false);
  const [activeTab, setActiveTab] = useState("correlations");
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
      const payload = await getIntelligenceReport(scanId);
      setData(payload);
      setReport(payload.report);
    } catch (err) {
      setError(err.message || "Unable to load the intelligence report.");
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
      const generated = await generateIntelligenceReport(scanId);
      setReusedNotice(Boolean(generated.reused_existing));
      const payload = await getIntelligenceReport(scanId);
      setData(payload);
      setReport(generated);
      setActiveTab("correlations");
    } catch (err) {
      setActionError(err.message || "Intelligence report generation failed.");
    } finally {
      setIsGenerating(false);
    }
  };

  const handleSelectHistory = async (reportId) => {
    if (!reportId || reportId === report?.report_id) return;
    setIsSwitching(true);
    setActionError(null);
    setReusedNotice(false);
    try {
      setReport(await getIntelligenceReportById(scanId, reportId));
    } catch (err) {
      setActionError(err.message || "Unable to load the selected report.");
    } finally {
      setIsSwitching(false);
    }
  };

  const findingIndex = useMemo(() => {
    const index = {};
    if (report) {
      Object.values(report.findings).forEach((list) => list.forEach((f) => (index[f.finding_id] = f)));
    }
    return index;
  }, [report]);

  const readiness = data?.readiness;
  const history = data?.history || [];
  const isLatest = report && history[0]?.report_id === report.report_id;

  const action = !isLoading && !error && (
    <button
      type="button"
      onClick={handleGenerate}
      disabled={isGenerating || !readiness?.can_generate}
      title={readiness?.can_generate ? "" : "Run at least one forensic analysis first."}
      className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3.5 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25 disabled:cursor-not-allowed disabled:opacity-50"
    >
      <RefreshCw aria-hidden="true" className={`h-3.5 w-3.5 ${isGenerating ? "animate-spin" : ""}`} />
      {isGenerating ? "Generating…" : report ? "Regenerate Report" : "Generate Report"}
    </button>
  );

  return (
    <SectionCard
      title="Unified Intelligence Report"
      subtitle="Phase 10 · deterministic evidence correlation across document, text and image forensics with Knowledge Base citations · no fraud probability"
      action={action}
    >
      {isLoading ? (
        <LoadingState message="Loading unified intelligence report..." />
      ) : error ? (
        <ErrorMessage title="Error loading intelligence report" message={error} onRetry={load} />
      ) : (
        <div className="space-y-5">
          {actionError && (
            <ErrorMessage title="Report action failed" message={actionError} onRetry={handleGenerate} />
          )}

          {readiness && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-tm-muted">
              <span>Analysis status:</span>
              <StatusPill status={(report || readiness).overall_status} />
              <span>
                · Knowledge Base sources: {readiness.knowledge_base_sources}
              </span>
            </div>
          )}

          <ModuleStatusGrid modules={report ? report.module_summaries : readiness?.modules || []} />

          {!report ? (
            <EmptyState
              icon={BrainCircuit}
              title="No intelligence report yet"
              description={
                readiness?.can_generate
                  ? "Generate a report to correlate the stored forensic results, attach Knowledge Base citations and list limitations. Source results are only read, never changed."
                  : "Run document forensics, text detection or image forensics first; the report summarizes their stored results."
              }
            />
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-tm-border bg-tm-bg/40 px-3 py-2 text-[11px] text-tm-muted">
                <span className="flex items-center gap-2">
                  {isLatest ? (
                    <CheckCircle2 aria-hidden="true" className="h-3.5 w-3.5 text-emerald-300" />
                  ) : (
                    <History aria-hidden="true" className="h-3.5 w-3.5 text-amber-300" />
                  )}
                  {isLatest ? "Latest report" : "Historical report"} · generated {formatTime(report.generated_at)} ·
                  integrity <StatusPill status={report.integrity.status} />
                  {reusedNotice && isLatest && <span className="text-tm-text">· inputs unchanged — existing report reused</span>}
                </span>
                {history.length > 0 && (
                  <label className="flex items-center gap-1.5">
                    <History aria-hidden="true" className="h-3.5 w-3.5" />
                    <span className="sr-only">Report history</span>
                    <select
                      value={report.report_id}
                      disabled={isSwitching}
                      onChange={(e) => handleSelectHistory(e.target.value)}
                      className="rounded-md border border-tm-border bg-tm-bg px-2 py-1 text-[11px] text-tm-text"
                    >
                      {history.map((h, i) => (
                        <option key={h.report_id} value={h.report_id}>
                          {i === 0 ? "Latest · " : ""}
                          {formatTime(h.generated_at)} · {h.finding_count} findings · {h.correlation_count} correlations ·{" "}
                          {h.citation_count} citations
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>

              {isSwitching ? (
                <LoadingState message="Loading historical report..." />
              ) : (
                <>
                  <ExecutiveSummary summary={report.executive_summary} />
                  <div role="tablist" className="flex flex-wrap gap-1.5 border-b border-tm-border pb-2">
                    {TABS.map(({ id, label, Icon }) => (
                      <button
                        key={id}
                        type="button"
                        role="tab"
                        aria-selected={activeTab === id}
                        onClick={() => setActiveTab(id)}
                        className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                          activeTab === id
                            ? "bg-tm-purple/20 text-tm-purple-light"
                            : "text-tm-muted hover:bg-tm-elevated hover:text-tm-text"
                        }`}
                      >
                        <Icon aria-hidden="true" className="h-3.5 w-3.5" />
                        {label}
                        {id === "correlations" && ` (${report.correlations.length})`}
                        {id === "knowledge" && ` (${report.knowledge.references.length})`}
                      </button>
                    ))}
                  </div>
                  <div role="tabpanel">
                    {activeTab === "correlations" && <CorrelationsView report={report} findingIndex={findingIndex} />}
                    {activeTab === "findings" && <FindingsView report={report} />}
                    {activeTab === "knowledge" && <KnowledgeView knowledge={report.knowledge} />}
                    {activeTab === "caveats" && <CaveatsView report={report} />}
                    {activeTab === "timeline" && <TimelineView report={report} />}
                  </div>
                </>
              )}
            </>
          )}
        </div>
      )}
    </SectionCard>
  );
}
