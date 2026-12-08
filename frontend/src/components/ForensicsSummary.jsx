import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  History,
  Info,
  Microscope,
  Play,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import EmptyState from "./EmptyState.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import EvidenceList from "./EvidenceList.jsx";
import FontAnalysisViewer from "./FontAnalysisViewer.jsx";
import LayoutFindings from "./LayoutFindings.jsx";
import LoadingState from "./LoadingState.jsx";
import MetadataViewer from "./MetadataViewer.jsx";
import OCRComparisonViewer from "./OCRComparisonViewer.jsx";
import PageForensicsViewer from "./PageForensicsViewer.jsx";
import SectionCard from "./SectionCard.jsx";
import SignatureStatus from "./SignatureStatus.jsx";
import {
  getDocumentForensics,
  getDocumentForensicsByRun,
  runDocumentForensics,
} from "../services/api.js";

const INTERPRETATION_THEME = {
  "No significant anomalies detected.": {
    cls: "border-emerald-500/40 bg-emerald-500/10 text-emerald-100",
    Icon: ShieldCheck,
    iconCls: "text-emerald-300",
  },
  "Some technical anomalies detected.": {
    cls: "border-amber-500/40 bg-amber-500/10 text-amber-100",
    Icon: AlertTriangle,
    iconCls: "text-amber-300",
  },
  "Multiple suspicious indicators detected.": {
    cls: "border-rose-500/45 bg-rose-500/10 text-rose-100",
    Icon: ShieldAlert,
    iconCls: "text-rose-300",
  },
  "Inconclusive.": {
    cls: "border-sky-500/40 bg-sky-500/10 text-sky-100",
    Icon: Info,
    iconCls: "text-sky-300",
  },
  "Analysis incomplete.": {
    cls: "border-tm-border bg-tm-elevated text-tm-muted",
    Icon: Info,
    iconCls: "text-tm-muted",
  },
};

const FORENSIC_TABS = [
  { id: "evidence", label: "Evidence & Explanations" },
  { id: "metadata", label: "Metadata & XMP/OOXML" },
  { id: "fonts", label: "Font Consistency" },
  { id: "layout", label: "Layout, Hidden & Revisions" },
  { id: "pages", label: "Page / Unit Breakdown" },
  { id: "signatures", label: "Digital Signatures" },
  { id: "ocr_cmp", label: "OCR vs. Native Text" },
];

function formatShortTime(isoString) {
  if (!isoString) return "—";
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export default function ForensicsSummary({ scanId }) {
  const [result, setResult] = useState(null);
  const [activeTab, setActiveTab] = useState("evidence");
  const [isLoadingStored, setIsLoadingStored] = useState(true);
  const [isRunning, setIsRunning] = useState(false);
  const [isSwitchingRun, setIsSwitchingRun] = useState(false);
  const [error, setError] = useState(null);

  const loadLatestForensics = useCallback(async () => {
    if (!scanId) return;
    setIsLoadingStored(true);
    setError(null);
    try {
      const data = await getDocumentForensics(scanId);
      setResult(data);
    } catch (err) {
      setError(err.message || "Unable to fetch stored forensic analysis.");
    } finally {
      setIsLoadingStored(false);
    }
  }, [scanId]);

  useEffect(() => {
    loadLatestForensics();
  }, [loadLatestForensics]);

  const handleRunForensics = async () => {
    if (!scanId || isRunning) return;
    setIsRunning(true);
    setError(null);
    try {
      const data = await runDocumentForensics(scanId);
      setResult(data);
      setActiveTab("evidence");
    } catch (err) {
      setError(err.message || "Document forensic analysis failed.");
      loadLatestForensics();
    } finally {
      setIsRunning(false);
    }
  };

  const handleSelectRun = async (runId) => {
    if (!scanId || !runId || runId === result?.run_id) return;
    setIsSwitchingRun(true);
    setError(null);
    try {
      const data = await getDocumentForensicsByRun(scanId, runId);
      setResult(data);
    } catch (err) {
      setError(err.message || "Unable to load selected historical forensic run.");
    } finally {
      setIsSwitchingRun(false);
    }
  };

  const hasRun = Boolean(result?.run_id);
  const previousRuns = result?.previous_runs || [];
  const interpTheme =
    INTERPRETATION_THEME[result?.overall_interpretation] ||
    INTERPRETATION_THEME["Inconclusive."];
  const InterpIcon = interpTheme.Icon;
  const sevCounts = result?.severity_counts || {
    high: 0,
    medium: 0,
    low: 0,
    info: 0,
  };
  const fontEvidence = (result?.evidence || []).filter(
    (e) => e.category === "font"
  );

  return (
    <SectionCard
      title="PDF & DOCX Document Forensics Engine"
      subtitle="Evidence-based metadata, font, layout, hidden-modification, revision, digital signature, and OCR discrepancy inspection"
    >
      <div className="space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 rounded-xl border border-tm-border bg-tm-bg/70 p-3.5">
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <span className="inline-flex items-center gap-1.5 text-tm-muted">
              <Microscope
                aria-hidden="true"
                className="h-4 w-4 text-tm-purple-light"
              />
              <span>
                Read-only structural analysis · Original uploaded bytes are
                never modified
              </span>
            </span>

            {previousRuns.length > 0 && (
              <label className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-sidebar px-2.5 py-1 text-xs text-tm-muted">
                <History
                  aria-hidden="true"
                  className="h-3.5 w-3.5 text-tm-purple-light"
                />
                <span>Forensic Run:</span>
                <select
                  aria-label="Previous forensic runs"
                  value={result?.run_id || ""}
                  disabled={isRunning || isSwitchingRun}
                  onChange={(e) => handleSelectRun(e.target.value)}
                  className="bg-transparent font-mono text-xs text-tm-text focus:outline-none"
                >
                  {previousRuns.map((run, idx) => (
                    <option
                      key={run.run_id}
                      value={run.run_id}
                      className="bg-tm-card text-tm-text"
                    >
                      {idx === 0 ? "Latest" : `Run -${idx}`} ·{" "}
                      {run.run_id.slice(0, 8)} ·{" "}
                      {formatShortTime(run.completed_at)} ({run.evidence_count}{" "}
                      items)
                    </option>
                  ))}
                </select>
              </label>
            )}
          </div>

          <button
            type="button"
            onClick={handleRunForensics}
            disabled={isRunning || !scanId}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-tm-purple px-4 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90 disabled:cursor-not-allowed disabled:opacity-55 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light shrink-0"
          >
            {isRunning ? (
              <>
                <progress
                  aria-label="Running document forensic analysis"
                  className="loading-spinner"
                />
                <span>Analyzing Document...</span>
              </>
            ) : (
              <>
                <Play aria-hidden="true" className="h-3.5 w-3.5" />
                <span>
                  {hasRun
                    ? "Re-run Forensic Analysis"
                    : "Run Forensic Analysis"}
                </span>
              </>
            )}
          </button>
        </div>

        {(error || result?.forensics_error) && (
          <ErrorMessage
            title="Document forensic analysis error"
            message={error || result?.forensics_error}
            onRetry={handleRunForensics}
          />
        )}

        {isLoadingStored ? (
          <LoadingState message="Checking stored document forensic runs..." />
        ) : isRunning ? (
          <LoadingState message="Inspecting metadata, fonts, geometric layout, hidden layers, revisions, and cryptographic signatures..." />
        ) : isSwitchingRun ? (
          <LoadingState message="Loading selected historical forensic run from MongoDB..." />
        ) : !hasRun ? (
          <EmptyState
            icon={Microscope}
            title="Forensic Analysis Not Yet Executed"
            description="Click Run Forensic Analysis above to inspect PDF/DOCX metadata, font consistency, geometric layout, hidden content, tracked changes, revisions, signatures, and stored OCR alignment."
          />
        ) : (
          <div className="space-y-4">
            {/* Overall Interpretation & Rule-Based Anomaly Score Banner */}
            <div
              className={`rounded-xl border p-4 space-y-3 ${interpTheme.cls}`}
            >
              <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-3">
                <div className="flex items-start gap-3">
                  <InterpIcon
                    aria-hidden="true"
                    className={`mt-0.5 h-5 w-5 shrink-0 ${interpTheme.iconCls}`}
                  />
                  <div>
                    <p className="text-sm font-semibold">
                      {result.overall_interpretation}
                    </p>
                    <p className="mt-0.5 font-mono text-[11px] opacity-85">
                      Run {result.run_id} · Format:{" "}
                      {String(result.document_type || "").toUpperCase()} ·
                      Engine v{result.analysis_version} ·{" "}
                      {result.processing_time_ms ?? 0} ms
                    </p>
                  </div>
                </div>

                <div className="rounded-lg border border-white/15 bg-black/25 px-3.5 py-2 text-right">
                  <p className="font-mono text-base font-bold text-tm-text">
                    {result.anomaly_score ?? 0} / 100
                  </p>
                  <p className="text-[10px] text-tm-muted">
                    {result.anomaly_score_label}
                  </p>
                </div>
              </div>

              {result.contributing_factors &&
                result.contributing_factors.length > 0 && (
                  <ul className="list-disc pl-6 text-xs space-y-0.5 opacity-95">
                    {result.contributing_factors.map((factor, idx) => (
                      <li key={idx}>{factor}</li>
                    ))}
                  </ul>
                )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/15 pt-2.5 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-full border border-rose-500/40 bg-rose-500/15 px-2.5 py-0.5 font-mono text-[11px] text-rose-200">
                    High: {sevCounts.high || 0}
                  </span>
                  <span className="rounded-full border border-amber-500/40 bg-amber-500/15 px-2.5 py-0.5 font-mono text-[11px] text-amber-200">
                    Medium: {sevCounts.medium || 0}
                  </span>
                  <span className="rounded-full border border-sky-500/40 bg-sky-500/15 px-2.5 py-0.5 font-mono text-[11px] text-sky-200">
                    Low: {sevCounts.low || 0}
                  </span>
                  <span className="rounded-full border border-tm-border bg-tm-elevated px-2.5 py-0.5 font-mono text-[11px] text-tm-muted">
                    Info: {sevCounts.info || 0}
                  </span>
                </div>

                {result.original_file_unchanged && (
                  <span className="inline-flex items-center gap-1 text-[11px] text-emerald-200">
                    <CheckCircle2 aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>Original SHA-256 Unchanged</span>
                  </span>
                )}
              </div>
            </div>

            {/* Warnings */}
            {result.warnings && result.warnings.length > 0 && (
              <div className="space-y-1.5">
                {result.warnings.map((w, idx) => (
                  <div
                    key={idx}
                    className="flex items-start gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
                  >
                    <AlertTriangle
                      aria-hidden="true"
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300"
                    />
                    <span>{w}</span>
                  </div>
                ))}
              </div>
            )}

            {/* Reliability Notice */}
            {result.reliability_notice && (
              <div className="flex items-start gap-2 rounded-lg border border-tm-border bg-tm-sidebar px-3.5 py-2.5 text-xs leading-relaxed text-tm-muted">
                <Info
                  aria-hidden="true"
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 text-tm-purple-light"
                />
                <p>{result.reliability_notice}</p>
              </div>
            )}

            {/* Single-row scrollable accessible tab bar (underline + color indicator per WCAG 1.4.1) */}
            <div
              role="tablist"
              aria-label="Document forensic analysis sections"
              className="flex overflow-x-auto border-b border-tm-border"
            >
              {FORENSIC_TABS.map((tab) => {
                const selected = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    id={`forensic-tab-${tab.id}`}
                    role="tab"
                    type="button"
                    aria-selected={selected}
                    onClick={(e) => {
                      setActiveTab(tab.id);
                      e.currentTarget.scrollIntoView({
                        block: "nearest",
                        inline: "nearest",
                      });
                    }}
                    className="forensic-tab relative flex-none px-3.5 py-2.5 text-xs font-medium text-tm-muted transition hover:text-tm-text focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            {/* Active Tab Panel */}
            <div
              role="tabpanel"
              aria-labelledby={`forensic-tab-${activeTab}`}
              tabIndex={0}
              className="focus:outline-none"
            >
              {activeTab === "evidence" && (
                <EvidenceList evidence={result.evidence || []} />
              )}
              {activeTab === "metadata" && (
                <MetadataViewer metadata={result.metadata_summary} />
              )}
              {activeTab === "fonts" && (
                <FontAnalysisViewer
                  fontSummary={result.font_summary}
                  fontEvidence={fontEvidence}
                />
              )}
              {activeTab === "layout" && (
                <LayoutFindings
                  layoutSummary={result.layout_summary}
                  hiddenSummary={result.hidden_content_summary}
                  revisionSummary={result.revision_summary}
                />
              )}
              {activeTab === "pages" && (
                <PageForensicsViewer
                  pageAnalyses={result.page_analyses || []}
                />
              )}
              {activeTab === "signatures" && (
                <SignatureStatus signatureSummary={result.signature_summary} />
              )}
              {activeTab === "ocr_cmp" && (
                <OCRComparisonViewer
                  ocrComparison={result.ocr_comparison_summary}
                />
              )}
            </div>
          </div>
        )}
      </div>
    </SectionCard>
  );
}
