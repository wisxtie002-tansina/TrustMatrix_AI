import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  CopyCheck,
  Cpu,
  Flame,
  History,
  Info,
  Microscope,
  Play,
  ShieldAlert,
  ShieldCheck,
  SlidersHorizontal,
} from "lucide-react";
import EmptyState from "./EmptyState.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import EvidenceList from "./EvidenceList.jsx";
import ImageMetadataViewer from "./ImageMetadataViewer.jsx";
import LoadingState from "./LoadingState.jsx";
import SectionCard from "./SectionCard.jsx";
import StatusBadge from "./StatusBadge.jsx";
import {
  getImageForensicArtifactUrl,
  getImageForensics,
  getImageForensicsByRun,
  getScanPreviewUrl,
  runImageForensics,
} from "../services/api.js";

const IMAGE_CATEGORY_LABELS = {
  all: "All Categories",
  metadata: "Metadata & EXIF",
  ela: "ELA (JPEG)",
  noise_residual: "Noise Residual",
  copy_move: "Copy-Move",
  resampling: "Resampling FFT",
  pretrained_model: "Model Adapter",
};

const INTERPRETATION_THEME = {
  "No significant technical anomalies detected.": {
    cls: "border-emerald-500/40 bg-emerald-500/10 text-emerald-100",
    Icon: ShieldCheck,
    iconCls: "text-emerald-300",
  },
  "Some technical anomaly indicators detected.": {
    cls: "border-amber-500/40 bg-amber-500/10 text-amber-100",
    Icon: AlertTriangle,
    iconCls: "text-amber-300",
  },
  "Multiple suspicious technical indicators detected.": {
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

const METHOD_BADGE = {
  completed: { status: "connected", label: "Completed" },
  not_applicable: { status: "planned", label: "Not Applicable" },
  inconclusive: { status: "queued", label: "Inconclusive" },
  failed: { status: "disconnected", label: "Failed" },
  deferred_no_verified_local_model: { status: "planned", label: "Deferred (Honest)" },
};

const IMAGE_TABS = [
  { id: "comparison", label: "Original vs Visualizations" },
  { id: "evidence", label: "Evidence & Explanations" },
  { id: "metadata", label: "EXIF & Metadata" },
  { id: "ela_noise", label: "ELA & Noise Residuals" },
  { id: "copy_resamp", label: "Copy-Move & Resampling" },
  { id: "model_audit", label: "Pretrained Model Audit" },
];

const VISUALIZATION_OPTIONS = [
  {
    key: "ela_heatmap",
    label: "ELA Heatmap (JPEG)",
    alignedOverlaySupported: true,
  },
  {
    key: "noise_residual",
    label: "Noise Residual Map",
    alignedOverlaySupported: true,
  },
  {
    key: "copy_move_overlay",
    label: "Copy-Move Candidates",
    alignedOverlaySupported: true,
  },
  {
    key: "resampling_map",
    label: "Resampling 2D FFT Spectrum",
    alignedOverlaySupported: false,
  },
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

function MetricBox({ label, value }) {
  return (
    <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
      <dt className="text-[11px] text-tm-muted">{label}</dt>
      <dd className="mt-1 font-mono text-xs sm:text-sm font-semibold text-tm-text break-words">
        {value ?? "—"}
      </dd>
    </div>
  );
}

export default function ImageForensicsSummary({ scanId, filename = "image" }) {
  const [result, setResult] = useState(null);
  const [activeTab, setActiveTab] = useState("comparison");
  const [selectedVisKey, setSelectedVisKey] = useState("noise_residual");
  const [overlayOpacity, setOverlayOpacity] = useState(0);

  const [isLoadingStored, setIsLoadingStored] = useState(true);
  const [isRunning, setIsRunning] = useState(false);
  const [isSwitchingRun, setIsSwitchingRun] = useState(false);
  const [error, setError] = useState(null);

  const pickDefaultVis = (data) => {
    if (data?.artifacts?.ela_heatmap?.available) {
      setSelectedVisKey("ela_heatmap");
    } else if (data?.artifacts?.noise_residual?.available) {
      setSelectedVisKey("noise_residual");
    } else {
      setSelectedVisKey("copy_move_overlay");
    }
    setOverlayOpacity(0);
  };

  const loadLatest = useCallback(async () => {
    if (!scanId) return;
    setIsLoadingStored(true);
    setError(null);
    try {
      const data = await getImageForensics(scanId);
      setResult(data);
      if (data?.run_id) {
        pickDefaultVis(data);
      }
    } catch (err) {
      setError(err.message || "Unable to fetch stored image forensics analysis.");
    } finally {
      setIsLoadingStored(false);
    }
  }, [scanId]);

  useEffect(() => {
    loadLatest();
  }, [loadLatest]);

  const handleRun = async () => {
    if (!scanId || isRunning) return;
    setIsRunning(true);
    setError(null);
    try {
      const data = await runImageForensics(scanId);
      setResult(data);
      pickDefaultVis(data);
      setActiveTab("comparison");
    } catch (err) {
      setError(err.message || "Image forensic analysis failed.");
      loadLatest();
    } finally {
      setIsRunning(false);
    }
  };

  const handleSelectRun = async (runId) => {
    if (!scanId || !runId || runId === result?.run_id) return;
    setIsSwitchingRun(true);
    setError(null);
    try {
      const data = await getImageForensicsByRun(scanId, runId);
      setResult(data);
      pickDefaultVis(data);
    } catch (err) {
      setError(err.message || "Unable to load selected historical image forensic run.");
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
  const artifacts = result?.artifacts || {};
  const activeVisMeta =
    VISUALIZATION_OPTIONS.find((v) => v.key === selectedVisKey) ||
    VISUALIZATION_OPTIONS[1];
  const activeArtifact = artifacts[selectedVisKey];

  const elaSum = result?.ela_summary;
  const noiseSum = result?.noise_summary;
  const copySum = result?.copy_move_summary;
  const resampSum = result?.resampling_summary;
  const modelSum = result?.pretrained_model_summary;

  return (
    <SectionCard
      title="Image Forensics Engine (Phase 8)"
      subtitle={`Non-destructive EXIF metadata, JPEG ELA, noise residual, copy-move, and 2D FFT resampling inspection for ${filename}`}
    >
      <div className="space-y-4">
        {/* Controls Toolbar */}
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 rounded-xl border border-tm-border bg-tm-bg/70 p-3.5">
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <span className="inline-flex items-center gap-1.5 text-tm-muted">
              <Microscope
                aria-hidden="true"
                className="h-4 w-4 text-tm-purple-light"
              />
              <span>
                Read-only forensic inspection · Original image SHA-256 preserved untouched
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
                  aria-label="Previous image forensic runs"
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
            onClick={handleRun}
            disabled={isRunning || !scanId}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-tm-purple px-4 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90 disabled:cursor-not-allowed disabled:opacity-55 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light shrink-0"
          >
            {isRunning ? (
              <>
                <progress
                  aria-label="Running image forensic analysis"
                  className="loading-spinner"
                />
                <span>Analyzing Image...</span>
              </>
            ) : (
              <>
                <Play aria-hidden="true" className="h-3.5 w-3.5" />
                <span>
                  {hasRun
                    ? "Re-run Image Forensics"
                    : "Run Image Forensics"}
                </span>
              </>
            )}
          </button>
        </div>

        {(error || result?.image_forensics_error) && (
          <ErrorMessage
            title="Image forensic analysis error"
            message={error || result?.image_forensics_error}
            onRetry={handleRun}
          />
        )}

        {isLoadingStored ? (
          <LoadingState message="Checking stored image forensic runs..." />
        ) : isRunning ? (
          <LoadingState message="Analyzing EXIF/XMP metadata, JPEG Error Level residuals, high-pass sensor noise, ORB+ZNCC copy-move regions, and 2D FFT resampling spectra..." />
        ) : isSwitchingRun ? (
          <LoadingState message="Loading selected historical image forensic run from MongoDB..." />
        ) : !hasRun ? (
          <EmptyState
            icon={Microscope}
            title="Image Forensics Not Yet Executed"
            description="Click Run Image Forensics above to inspect EXIF/XMP metadata, JPEG ELA heatmap, local noise residuals, copy-move regions, and 2D FFT resampling traces."
          />
        ) : (
          <div className="space-y-4">
            {/* Overall Interpretation & Technical Anomaly Index Banner */}
            <div className={`rounded-xl border p-4 space-y-3 ${interpTheme.cls}`}>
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
                      Run {result.run_id} · {result.image_format}{" "}
                      {result.dimensions
                        ? `(${result.dimensions.width}×${result.dimensions.height}px)`
                        : ""}{" "}
                      · Engine v{result.analysis_version} ·{" "}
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

            {/* Per-Method Execution Status Row */}
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6 text-xs">
              {[
                ["EXIF / Metadata", result.method_statuses?.metadata],
                ["JPEG ELA", result.method_statuses?.ela],
                ["Noise Residual", result.method_statuses?.noise_residual],
                ["Copy-Move", result.method_statuses?.copy_move],
                ["Resampling FFT", result.method_statuses?.resampling],
                ["Pretrained Model", result.method_statuses?.pretrained_model],
              ].map(([label, st]) => {
                const b = METHOD_BADGE[st] || {
                  status: "planned",
                  label: st || "Unknown",
                };
                return (
                  <div
                    key={label}
                    className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5 flex flex-col justify-between gap-1.5"
                  >
                    <span className="text-[11px] font-medium text-tm-muted">
                      {label}
                    </span>
                    <StatusBadge status={b.status} label={b.label} />
                  </div>
                );
              })}
            </div>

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

            {result.reliability_notice && (
              <div className="flex items-start gap-2 rounded-lg border border-tm-border bg-tm-sidebar px-3.5 py-2.5 text-xs leading-relaxed text-tm-muted">
                <Info
                  aria-hidden="true"
                  className="mt-0.5 h-3.5 w-3.5 shrink-0 text-tm-purple-light"
                />
                <p>{result.reliability_notice}</p>
              </div>
            )}

            {/* Single-row Accessible Tab Bar */}
            <div
              role="tablist"
              aria-label="Image forensic analysis sections"
              className="flex overflow-x-auto border-b border-tm-border"
            >
              {IMAGE_TABS.map((tab) => {
                const selected = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    id={`img-forensic-tab-${tab.id}`}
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

            {/* Active Tab Content */}
            <div
              role="tabpanel"
              aria-labelledby={`img-forensic-tab-${activeTab}`}
              tabIndex={0}
              className="focus:outline-none"
            >
              {activeTab === "comparison" && (
                <div className="space-y-4">
                  <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 rounded-xl border border-tm-border bg-tm-bg/70 p-3 text-xs">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {VISUALIZATION_OPTIONS.map((opt) => {
                        const art = artifacts[opt.key];
                        const isSel = selectedVisKey === opt.key;
                        return (
                          <button
                            key={opt.key}
                            type="button"
                            onClick={() => {
                              setSelectedVisKey(opt.key);
                              if (!opt.alignedOverlaySupported) {
                                setOverlayOpacity(0);
                              }
                            }}
                            className={`rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                              isSel
                                ? "border-tm-purple/60 bg-tm-purple/20 text-tm-text"
                                : "border-tm-border bg-tm-sidebar text-tm-muted hover:text-tm-text"
                            }`}
                          >
                            {opt.label}
                            {art?.available === false ? " (N/A)" : ""}
                          </button>
                        );
                      })}
                    </div>

                    {activeVisMeta.alignedOverlaySupported &&
                      activeArtifact?.available && (
                        <label className="inline-flex items-center gap-2 text-tm-muted shrink-0">
                          <SlidersHorizontal
                            aria-hidden="true"
                            className="h-3.5 w-3.5 text-tm-purple-light"
                          />
                          <span>Blend on Original:</span>
                          <input
                            type="range"
                            min={0}
                            max={100}
                            step={5}
                            value={overlayOpacity}
                            onChange={(e) =>
                              setOverlayOpacity(Number(e.target.value))
                            }
                            aria-label="Overlay visualization opacity on original image"
                            className="accent-tm-purple w-24"
                          />
                          <span className="font-mono text-[11px] text-tm-text w-9 text-right">
                            {overlayOpacity}%
                          </span>
                        </label>
                      )}
                  </div>

                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3.5">
                      <p className="mb-2 text-xs font-semibold text-tm-text">
                        Original Uploaded Image (Unaltered
                        {overlayOpacity > 0 && activeArtifact?.available
                          ? ` + ${overlayOpacity}% Overlay`
                          : ""}
                        )
                      </p>
                      <div className="relative mx-auto flex max-h-80 w-full items-center justify-center overflow-hidden rounded-md bg-black/30">
                        <img
                          src={getScanPreviewUrl(scanId, "original")}
                          alt={`Original uploaded image ${filename}`}
                          className="max-h-80 w-auto object-contain"
                        />
                        {overlayOpacity > 0 &&
                          activeVisMeta.alignedOverlaySupported &&
                          activeArtifact?.available && (
                            <img
                              src={getImageForensicArtifactUrl(
                                scanId,
                                selectedVisKey,
                                result.run_id
                              )}
                              alt=""
                              aria-hidden="true"
                              style={{ opacity: overlayOpacity / 100 }}
                              className="pointer-events-none absolute inset-0 mx-auto max-h-80 w-auto object-contain"
                            />
                          )}
                      </div>
                    </div>

                    <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3.5">
                      <p className="mb-2 text-xs font-semibold text-tm-text">
                        {activeVisMeta.label}
                      </p>
                      {activeArtifact?.available ? (
                        <div className="flex max-h-80 w-full items-center justify-center overflow-hidden rounded-md bg-black/30">
                          <img
                            src={getImageForensicArtifactUrl(
                              scanId,
                              selectedVisKey,
                              result.run_id
                            )}
                            alt={`${activeVisMeta.label} for ${filename}`}
                            className="max-h-80 w-auto object-contain"
                          />
                        </div>
                      ) : (
                        <div className="flex h-64 flex-col items-center justify-center gap-2 rounded-md border border-dashed border-tm-border bg-tm-bg/60 p-4 text-center text-xs text-tm-muted">
                          <Info
                            aria-hidden="true"
                            className="h-5 w-5 text-tm-purple-light"
                          />
                          <p className="font-medium text-tm-text">
                            Visualization Not Available
                          </p>
                          <p>
                            {activeArtifact?.reason ||
                              "This visualization could not be generated for the uploaded format."}
                          </p>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {activeTab === "evidence" && (
                <EvidenceList
                  evidence={result.evidence || []}
                  categoryLabels={IMAGE_CATEGORY_LABELS}
                  emptyMessage="No image forensic anomalies or indicators were recorded for this run."
                />
              )}

              {activeTab === "metadata" && (
                <ImageMetadataViewer metadata={result.metadata_summary} />
              )}

              {activeTab === "ela_noise" && (
                <div className="space-y-4">
                  {/* ELA Section */}
                  <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
                        <Flame
                          aria-hidden="true"
                          className="h-4 w-4 text-tm-purple-light"
                        />
                        <span>Error Level Analysis (ELA)</span>
                      </div>
                      <StatusBadge
                        status={
                          METHOD_BADGE[elaSum?.status]?.status || "planned"
                        }
                        label={
                          METHOD_BADGE[elaSum?.status]?.label ||
                          elaSum?.status ||
                          "Unknown"
                        }
                      />
                    </div>

                    {!elaSum?.applicable ? (
                      <p className="rounded-lg border border-tm-border bg-tm-bg/60 p-3 text-xs text-tm-muted">
                        {elaSum?.reason ||
                          "ELA applies exclusively to lossy JPEG compression."}
                      </p>
                    ) : (
                      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
                        <MetricBox
                          label="Reference Quality"
                          value={`Q${elaSum.recompress_quality}`}
                        />
                        <MetricBox
                          label="Quant Tables"
                          value={elaSum.quantization_table_count}
                        />
                        <MetricBox
                          label="Mean Error"
                          value={elaSum.global_mean_error}
                        />
                        <MetricBox
                          label="Block Median / Max"
                          value={`${elaSum.block_median_error ?? "—"} / ${
                            elaSum.block_max_error ?? "—"
                          }`}
                        />
                        <MetricBox
                          label="Non-Edge Outliers"
                          value={
                            elaSum.non_edge_outlier_ratio != null
                              ? `${(elaSum.non_edge_outlier_ratio * 100).toFixed(
                                  2
                                )}%`
                              : "—"
                          }
                        />
                        <MetricBox
                          label="Hotspot Clusters"
                          value={(elaSum.hotspot_regions || []).length}
                        />
                      </dl>
                    )}

                    {(elaSum?.hotspot_regions || []).length > 0 && (
                      <div className="space-y-1.5 text-xs">
                        <p className="font-medium text-tm-muted">
                          ELA Hotspot Regions (px):
                        </p>
                        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                          {elaSum.hotspot_regions.map((hr, idx) => (
                            <div
                              key={idx}
                              className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-3 py-2 font-mono text-[11px] text-amber-100"
                            >
                              Region #{idx + 1}: ({hr.region?.x0},{" "}
                              {hr.region?.y0}) → ({hr.region?.x1},{" "}
                              {hr.region?.y1}) · {hr.block_area} blocks · mean
                              err {hr.mean_ela_error}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Noise Residual Section */}
                  <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
                        <Activity
                          aria-hidden="true"
                          className="h-4 w-4 text-tm-purple-light"
                        />
                        <span>2nd-Order Local Noise Residual Analysis</span>
                      </div>
                      <StatusBadge
                        status={
                          METHOD_BADGE[noiseSum?.status]?.status || "planned"
                        }
                        label={
                          METHOD_BADGE[noiseSum?.status]?.label ||
                          noiseSum?.status ||
                          "Unknown"
                        }
                      />
                    </div>

                    {noiseSum?.status === "completed" ? (
                      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                        <MetricBox
                          label="Median Noise σ"
                          value={noiseSum.global_noise_sigma_median}
                        />
                        <MetricBox
                          label="Block Noise CV"
                          value={noiseSum.block_noise_cv}
                        />
                        <MetricBox
                          label="p10 / p90 σ"
                          value={`${noiseSum.p10_sigma} / ${noiseSum.p90_sigma}`}
                        />
                        <MetricBox
                          label="Outlier Ratio"
                          value={
                            noiseSum.inconsistent_block_ratio != null
                              ? `${(
                                  noiseSum.inconsistent_block_ratio * 100
                                ).toFixed(2)}%`
                              : "—"
                          }
                        />
                        <MetricBox
                          label="Inconsistent Clusters"
                          value={(noiseSum.inconsistent_regions || []).length}
                        />
                      </dl>
                    ) : (
                      <p className="text-xs text-tm-muted">
                        {noiseSum?.reason ||
                          "Noise residual analysis inconclusive."}
                      </p>
                    )}

                    {(noiseSum?.inconsistent_regions || []).length > 0 && (
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 text-xs">
                        {noiseSum.inconsistent_regions.map((nr, idx) => (
                          <div
                            key={idx}
                            className="rounded-lg border border-tm-border bg-tm-bg/60 px-3 py-2 font-mono text-[11px] text-tm-text"
                          >
                            {nr.kind}: ({nr.region?.x0}, {nr.region?.y0}) → (
                            {nr.region?.x1}, {nr.region?.y1}) · local σ{" "}
                            {nr.local_noise_sigma} vs baseline{" "}
                            {nr.global_median_sigma}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {activeTab === "copy_resamp" && (
                <div className="space-y-4">
                  {/* Copy-Move Section */}
                  <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
                        <CopyCheck
                          aria-hidden="true"
                          className="h-4 w-4 text-tm-purple-light"
                        />
                        <span>Copy-Move Duplication Detection (ORB + RANSAC + ZNCC)</span>
                      </div>
                      <StatusBadge
                        status={
                          METHOD_BADGE[copySum?.status]?.status || "planned"
                        }
                        label={
                          METHOD_BADGE[copySum?.status]?.label ||
                          copySum?.status ||
                          "Unknown"
                        }
                      />
                    </div>

                    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                      <MetricBox
                        label="ORB Keypoints"
                        value={copySum?.keypoint_count ?? 0}
                      />
                      <MetricBox
                        label="Candidate Clone Pairs"
                        value={copySum?.candidate_pair_count ?? 0}
                      />
                      <MetricBox
                        label="Suppressed Texture/Grid Clusters"
                        value={copySum?.suppressed_periodic_clusters ?? 0}
                      />
                      <MetricBox
                        label="Periodic Pattern Guard"
                        value={
                          copySum?.periodic_pattern_suppressed
                            ? "Active (Lattice)"
                            : "Standard"
                        }
                      />
                    </dl>

                    {(copySum?.candidate_regions || []).length > 0 && (
                      <div className="space-y-2 text-xs">
                        <p className="font-medium text-tm-text">
                          Matched Source → Target Region Pairs:
                        </p>
                        {copySum.candidate_regions.map((pair, idx) => (
                          <div
                            key={idx}
                            className="rounded-lg border border-tm-purple/35 bg-tm-purple/10 p-3 font-mono text-[11px] text-tm-text space-y-1"
                          >
                            <div>
                              Pair #{idx + 1} · Inliers={pair.match_count} ·
                              ZNCC={pair.patch_zncc} · Shift=(
                              {pair.shift_vector_px?.join(", ")}) px
                            </div>
                            <div className="text-tm-muted">
                              Source: ({pair.source_region?.x0},{" "}
                              {pair.source_region?.y0}) → (
                              {pair.source_region?.x1},{" "}
                              {pair.source_region?.y1}) | Match: (
                              {pair.target_region?.x0},{" "}
                              {pair.target_region?.y0}) → (
                              {pair.target_region?.x1},{" "}
                              {pair.target_region?.y1})
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Resampling Section */}
                  <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
                        <Activity
                          aria-hidden="true"
                          className="h-4 w-4 text-tm-purple-light"
                        />
                        <span>Interpolation &amp; Resampling Periodicity (2D FFT)</span>
                      </div>
                      <StatusBadge
                        status={
                          METHOD_BADGE[resampSum?.status]?.status || "planned"
                        }
                        label={
                          METHOD_BADGE[resampSum?.status]?.label ||
                          resampSum?.status ||
                          "Unknown"
                        }
                      />
                    </div>

                    {resampSum?.status === "completed" ? (
                      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                        <MetricBox
                          label="Native Window"
                          value={
                            resampSum.inspected_window
                              ? `${resampSum.inspected_window[0]} × ${resampSum.inspected_window[1]} px`
                              : "—"
                          }
                        />
                        <MetricBox
                          label="Non-Grid Peak SNR"
                          value={resampSum.non_grid_peak_snr}
                        />
                        <MetricBox
                          label="Max Quadrant SNR"
                          value={resampSum.max_quadrant_snr}
                        />
                        <MetricBox
                          label="JPEG 8×8 Grid SNR"
                          value={resampSum.jpeg_8x8_grid_snr}
                        />
                      </dl>
                    ) : (
                      <p className="text-xs text-tm-muted">
                        {resampSum?.reason || "Resampling analysis inconclusive."}
                      </p>
                    )}
                  </div>
                </div>
              )}

              {activeTab === "model_audit" && (
                <div className="rounded-xl border border-tm-border bg-tm-sidebar p-4 space-y-4 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-semibold text-tm-text">
                      <Cpu
                        aria-hidden="true"
                        className="h-4 w-4 text-tm-purple-light"
                      />
                      <span>Pretrained Image Forensic Model Investigation</span>
                    </div>
                    <StatusBadge
                      status="planned"
                      label={modelSum?.available ? "Verified Active" : "Deferred"}
                    />
                  </div>

                  <p className="leading-relaxed text-tm-muted">
                    {modelSum?.message}
                  </p>

                  <div className="space-y-2">
                    <p className="font-semibold text-tm-text">
                      Audited Open-Source Candidates:
                    </p>
                    {(modelSum?.audited_candidates || []).map((cand) => (
                      <div
                        key={cand.candidate_id}
                        className="rounded-lg border border-tm-border bg-tm-bg/60 p-3 space-y-1"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono font-semibold text-tm-purple-light">
                            {cand.source}
                          </span>
                          <span className="rounded-md border border-tm-border bg-tm-elevated px-2 py-0.5 font-mono text-[10px] text-tm-muted">
                            {cand.license} · {cand.decision}
                          </span>
                        </div>
                        <p className="text-tm-muted leading-relaxed">
                          {cand.evaluation_evidence}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </SectionCard>
  );
}
