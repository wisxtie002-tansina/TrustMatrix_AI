import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  ExternalLink,
  History,
  Info,
  PackageSearch,
  RefreshCw,
  ScanBarcode,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import EmptyState from "./EmptyState.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import LoadingState from "./LoadingState.jsx";
import SectionCard from "./SectionCard.jsx";
import {
  getBarcodeAnalysis,
  getBarcodeAnalysisById,
  getScanPreviewUrl,
  runBarcodeAnalysis,
} from "../services/api.js";

const STATE_THEME = {
  valid: { label: "Valid", stroke: "#34d399", cls: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200", Icon: CheckCircle2 },
  invalid: { label: "Invalid", stroke: "#fb7185", cls: "border-rose-500/40 bg-rose-500/10 text-rose-200", Icon: XCircle },
  unreadable: { label: "Unreadable", stroke: "#fbbf24", cls: "border-amber-500/40 bg-amber-500/10 text-amber-200", Icon: AlertTriangle },
};

const CATALOG_THEME = {
  found: "border-emerald-500/30 bg-emerald-500/5",
  not_found: "border-tm-border bg-tm-bg/60",
  timeout: "border-amber-500/30 bg-amber-500/5",
  error: "border-amber-500/30 bg-amber-500/5",
  disabled: "border-tm-border bg-tm-bg/60",
  not_applicable: "border-tm-border bg-tm-bg/60",
  skipped: "border-tm-border bg-tm-bg/60",
};

const CATALOG_LABEL = {
  found: "Listed in catalog",
  not_found: "Not listed",
  timeout: "Catalog timed out",
  error: "Catalog unavailable",
  disabled: "Catalog lookup disabled",
  not_applicable: "No catalog lookup",
  skipped: "Lookup skipped",
};

const FIELD_LABEL = {
  product_name: "Product name",
  generic_name: "Generic name",
  brands: "Brand",
  quantity: "Quantity",
  categories: "Categories",
  countries: "Countries",
};

const PASS_LABEL = {
  original: "original",
  contrast_enhanced: "contrast enhanced",
  upscaled_2x: "upscaled 2×",
  binarized_otsu: "binarized",
  denoised_sharpened: "denoised + sharpened",
};

function stateOf(b) {
  if (b.decode_status === "unreadable") return "unreadable";
  return b.is_valid ? "valid" : "invalid";
}

function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

function points(polygon) {
  return polygon.map((p) => `${p.x},${p.y}`).join(" ");
}

function Stat({ label, value, tone = "text-tm-text" }) {
  return (
    <div className="rounded-lg border border-tm-border bg-tm-bg/60 px-3 py-2">
      <p className="text-[10px] uppercase tracking-wide text-tm-muted">{label}</p>
      <p className={`text-lg font-semibold ${tone}`}>{value}</p>
    </div>
  );
}

function Overlay({ scanId, analysis, activeId, onActivate }) {
  const [failed, setFailed] = useState(false);
  const { width, height } = analysis.input;
  if (failed) {
    return (
      <p className="rounded-lg border border-tm-border bg-tm-bg/60 p-3 text-xs text-tm-muted">
        The image preview is unavailable, so positions are listed as pixel coordinates below.
      </p>
    );
  }
  return (
    <figure className="space-y-1.5">
      <div className="relative overflow-hidden rounded-lg border border-tm-border bg-black/30">
        <img
          src={getScanPreviewUrl(scanId, "original")}
          alt="Analyzed image with detected barcode positions outlined"
          className="block h-auto w-full"
          onError={() => setFailed(true)}
        />
        <svg
          viewBox={`0 0 ${width} ${height}`}
          preserveAspectRatio="none"
          className="absolute inset-0 h-full w-full"
          role="img"
          aria-label={`${analysis.barcodes.length} detected barcode outline(s)`}
        >
          {analysis.unsupported_symbols.map((u) => (
            <polygon
              key={u.symbol_id}
              points={points(u.polygon)}
              fill="rgba(148,163,184,0.12)"
              stroke="#94a3b8"
              strokeDasharray="8 6"
              strokeWidth={Math.max(2, width / 400)}
              vectorEffect="non-scaling-stroke"
            />
          ))}
          {analysis.barcodes.map((b, i) => {
            const theme = STATE_THEME[stateOf(b)];
            const active = activeId === b.barcode_id;
            return (
              <g
                key={b.barcode_id}
                onMouseEnter={() => onActivate(b.barcode_id)}
                onMouseLeave={() => onActivate(null)}
                className="cursor-pointer"
              >
                <polygon
                  points={points(b.polygon)}
                  fill={active ? `${theme.stroke}40` : `${theme.stroke}1f`}
                  stroke={theme.stroke}
                  strokeWidth={active ? 4 : 2.5}
                  vectorEffect="non-scaling-stroke"
                />
                <text
                  x={b.bounding_box.x + 4}
                  y={Math.max(b.bounding_box.y - 6, 14)}
                  fill={theme.stroke}
                  fontSize={Math.max(14, width / 45)}
                  fontWeight="700"
                  paintOrder="stroke"
                  stroke="#0b0b12"
                  strokeWidth={3}
                >
                  {i + 1}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <figcaption className="flex flex-wrap gap-3 text-[11px] text-tm-muted">
        {Object.entries(STATE_THEME).map(([key, t]) => (
          <span key={key} className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: t.stroke }} />
            {t.label}
          </span>
        ))}
        {analysis.unsupported_symbols.length > 0 && <span>dashed grey: unsupported format</span>}
        <span>
          {width} × {height} px
        </span>
      </figcaption>
    </figure>
  );
}

function CatalogBlock({ catalog }) {
  if (!catalog) return null;
  const product = catalog.product || {};
  const listed = Object.keys(FIELD_LABEL).filter((key) => product[key]);
  return (
    <div className={`rounded-lg border p-3 text-xs ${CATALOG_THEME[catalog.status] || CATALOG_THEME.not_applicable}`}>
      <p className="flex items-center gap-1.5 font-medium text-tm-text">
        <PackageSearch aria-hidden="true" className="h-3.5 w-3.5 text-tm-purple-light" />
        {CATALOG_LABEL[catalog.status] || catalog.status}
        {catalog.status === "found" && <span className="font-normal text-tm-muted">· {catalog.source}</span>}
      </p>
      {catalog.status === "found" ? (
        <>
          <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-1 sm:grid-cols-2">
            {listed.map((key) => (
              <div key={key} className="min-w-0">
                <dt className="text-[10px] uppercase tracking-wide text-tm-muted">{FIELD_LABEL[key]}</dt>
                <dd className="break-words text-tm-text">
                  {Array.isArray(product[key]) ? product[key].join(", ") : product[key]}
                </dd>
              </div>
            ))}
          </dl>
          {catalog.unavailable_fields.length > 0 && (
            <p className="mt-2 text-[11px] text-tm-muted">
              Not provided by the catalog: {catalog.unavailable_fields.map((f) => FIELD_LABEL[f] || f).join(", ")}.
            </p>
          )}
          <p className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-tm-muted">
            <span>
              Retrieved {formatTime(catalog.retrieved_at)}
              {catalog.from_cache ? " (cached)" : ""}
            </span>
            {catalog.source_url && (
              <a
                href={catalog.source_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-tm-purple-light hover:underline"
              >
                View catalog entry <ExternalLink aria-hidden="true" className="h-3 w-3" />
              </a>
            )}
          </p>
        </>
      ) : (
        <p className={`mt-1 ${catalog.status === "timeout" || catalog.status === "error" ? "text-amber-200" : "text-tm-muted"}`}>
          {catalog.message}
        </p>
      )}
    </div>
  );
}

function BarcodeCard({ b, index, active, onActivate }) {
  const [copied, setCopied] = useState(false);
  const state = stateOf(b);
  const theme = STATE_THEME[state];
  const v = b.validation;
  const copy = async () => {
    if (!b.value || !navigator.clipboard) return;
    try {
      await navigator.clipboard.writeText(b.value);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* clipboard unavailable: ignore */
    }
  };
  return (
    <li
      tabIndex={0}
      onMouseEnter={() => onActivate(b.barcode_id)}
      onMouseLeave={() => onActivate(null)}
      onFocus={() => onActivate(b.barcode_id)}
      onBlur={() => onActivate(null)}
      className={`space-y-3 rounded-lg border bg-tm-bg/60 p-3.5 outline-none transition ${
        active ? "border-tm-purple/60 ring-1 ring-tm-purple/40" : "border-tm-border"
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <p className="flex flex-wrap items-center gap-2 text-xs">
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-tm-elevated text-[11px] font-semibold text-tm-text">
              {index + 1}
            </span>
            <span className="rounded-md border border-tm-border bg-tm-elevated px-2 py-0.5 font-semibold text-tm-text">
              {b.format}
            </span>
            <span className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-medium ${theme.cls}`}>
              <theme.Icon aria-hidden="true" className="h-3 w-3" />
              {theme.label}
            </span>
            {b.duplicate_group_id && (
              <span className="rounded-md border border-sky-500/40 bg-sky-500/10 px-2 py-0.5 text-sky-200">
                Duplicate · {b.duplicate_group_id}
              </span>
            )}
          </p>
          {b.value ? (
            <p className="flex items-center gap-2">
              <span className="break-all font-mono text-base text-tm-text">{b.value}</span>
              <button
                type="button"
                onClick={copy}
                className="rounded p-1 text-tm-muted hover:text-tm-text"
                aria-label={`Copy decoded value of barcode ${index + 1}`}
              >
                {copied ? <CheckCircle2 aria-hidden="true" className="h-3.5 w-3.5 text-emerald-300" /> : <Copy aria-hidden="true" className="h-3.5 w-3.5" />}
              </button>
            </p>
          ) : (
            <p className="text-sm text-tm-muted">No value could be decoded.</p>
          )}
          {b.format === "UPC-A" && b.gtin_13 && (
            <p className="text-[11px] text-tm-muted">
              GTIN-13 form: <span className="font-mono">{b.gtin_13}</span>
            </p>
          )}
        </div>
        <p className="text-right text-[11px] text-tm-muted">
          x {b.bounding_box.x}, y {b.bounding_box.y}
          <br />
          {b.bounding_box.width} × {b.bounding_box.height} px
          {b.rotation_degrees ? ` · ${b.rotation_degrees}°` : ""}
        </p>
      </div>

      <div className={`rounded-lg border p-2.5 text-xs ${theme.cls}`}>
        <p className="font-medium">
          Checksum:{" "}
          {v.checksum_status === "valid" ? "valid" : v.checksum_status === "invalid" ? "invalid" : "not evaluated"}
          {v.expected_check_digit !== null && v.actual_check_digit !== null && (
            <span className="font-normal">
              {" "}
              · check digit {v.actual_check_digit}
              {v.checksum_status === "invalid" ? `, expected ${v.expected_check_digit}` : ""}
            </span>
          )}
        </p>
        <p className="mt-1 text-[11px] opacity-90">{v.explanation}</p>
        {b.decoder_note && <p className="mt-1 text-[11px] opacity-90">{b.decoder_note}</p>}
      </div>

      {b.format !== "Code 128" && b.is_valid && (
        <p className="text-[11px] text-tm-muted">{b.classification_note}</p>
      )}
      <CatalogBlock catalog={b.catalog} />
      <p className="text-[11px] text-tm-muted">
        Read by: {b.detected_in_passes.map((p) => PASS_LABEL[p] || p).join(", ")}
      </p>
    </li>
  );
}

export default function BarcodeAnalysisPanel({ scanId, autoRun = false, onAnalyzed, showImage = true }) {
  const [data, setData] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);
  const [isRunning, setIsRunning] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [isSwitching, setIsSwitching] = useState(false);
  const [reused, setReused] = useState(false);
  const [activeId, setActiveId] = useState(null);
  const autoRanFor = useRef(null);
  // Kept in a ref so an inline callback from the parent never re-triggers loading.
  const onAnalyzedRef = useRef(onAnalyzed);
  useEffect(() => {
    onAnalyzedRef.current = onAnalyzed;
  }, [onAnalyzed]);

  const run = useCallback(async () => {
    if (!scanId) return;
    setIsRunning(true);
    setActionError(null);
    try {
      const result = await runBarcodeAnalysis(scanId);
      setReused(Boolean(result.reused_existing));
      setAnalysis(result);
      setData(await getBarcodeAnalysis(scanId));
      onAnalyzedRef.current?.(result);
    } catch (err) {
      setActionError(err.message || "Barcode analysis failed.");
    } finally {
      setIsRunning(false);
    }
  }, [scanId]);

  const load = useCallback(async () => {
    if (!scanId) return;
    setIsLoading(true);
    setError(null);
    try {
      const payload = await getBarcodeAnalysis(scanId);
      setData(payload);
      setAnalysis(payload.analysis);
      if (autoRun && !payload.analysis && autoRanFor.current !== scanId) {
        autoRanFor.current = scanId;
        run();
      }
    } catch (err) {
      setError(err.message || "Unable to load barcode analysis.");
    } finally {
      setIsLoading(false);
    }
  }, [scanId, autoRun, run]);

  useEffect(() => {
    load();
  }, [load]);

  const handleSelect = async (analysisId) => {
    if (!analysisId || analysisId === analysis?.analysis_id) return;
    setIsSwitching(true);
    setActionError(null);
    setReused(false);
    try {
      setAnalysis(await getBarcodeAnalysisById(scanId, analysisId));
    } catch (err) {
      setActionError(err.message || "Unable to load the selected analysis.");
    } finally {
      setIsSwitching(false);
    }
  };

  const history = data?.history || [];
  const isLatest = analysis && history[0]?.analysis_id === analysis.analysis_id;
  const s = analysis?.summary;

  return (
    <SectionCard
      title="Barcode Analysis"
      subtitle="Phase 12 · EAN-13, UPC-A and Code 128 decoding, check-digit validation and product catalog lookup"
      action={
        !isLoading &&
        !error && (
          <button
            type="button"
            onClick={run}
            disabled={isRunning}
            className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3.5 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25 disabled:opacity-50"
          >
            <RefreshCw aria-hidden="true" className={`h-3.5 w-3.5 ${isRunning ? "animate-spin" : ""}`} />
            {isRunning ? "Analyzing…" : analysis ? "Re-analyze" : "Analyze Barcodes"}
          </button>
        )
      }
    >
      {isLoading ? (
        <LoadingState message="Loading barcode analysis..." />
      ) : error ? (
        <ErrorMessage title="Error loading barcode analysis" message={error} onRetry={load} />
      ) : (
        <div className="space-y-5">
          {actionError && <ErrorMessage title="Barcode analysis failed" message={actionError} onRetry={run} />}
          {isRunning && !analysis ? (
            <LoadingState message="Decoding barcodes and checking the product catalog..." />
          ) : !analysis ? (
            <EmptyState
              icon={ScanBarcode}
              title="No barcode analysis yet"
              description="Analyze Barcodes decodes EAN-13, UPC-A and Code 128 symbols in this image, validates their check digits and looks up valid product numbers. The uploaded image is only read."
            />
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-tm-border bg-tm-bg/40 px-3 py-2 text-[11px] text-tm-muted">
                <span className="flex flex-wrap items-center gap-2">
                  <ScanBarcode aria-hidden="true" className="h-3.5 w-3.5 text-tm-purple-light" />
                  {isLatest ? "Latest analysis" : "Historical analysis"} · {formatTime(analysis.created_at)} ·{" "}
                  {analysis.engine.name} {analysis.engine.version}
                  {reused && isLatest && <span className="text-tm-text">· same image and results — stored analysis reused</span>}
                </span>
                {history.length > 0 && (
                  <label className="flex items-center gap-1.5">
                    <History aria-hidden="true" className="h-3.5 w-3.5" />
                    <span className="sr-only">Barcode analysis history</span>
                    <select
                      value={analysis.analysis_id}
                      disabled={isSwitching}
                      onChange={(e) => handleSelect(e.target.value)}
                      className="rounded-md border border-tm-border bg-tm-bg px-2 py-1 text-[11px] text-tm-text"
                    >
                      {history.map((h, i) => (
                        <option key={h.analysis_id} value={h.analysis_id}>
                          {i === 0 ? "Latest · " : ""}
                          {formatTime(h.created_at)} · {h.valid_count}/{h.total_detected} valid
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>

              {isSwitching ? (
                <LoadingState message="Loading historical analysis..." />
              ) : (
                <>
                  <p className="flex items-start gap-2 text-sm text-tm-text">
                    <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light" />
                    {analysis.message}
                  </p>

                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
                    <Stat label="Detected" value={s.total_detected} />
                    <Stat label="Valid" value={s.valid_count} tone="text-emerald-300" />
                    <Stat label="Invalid" value={s.invalid_count} tone={s.invalid_count ? "text-rose-300" : "text-tm-text"} />
                    <Stat label="Unreadable" value={s.unreadable_count} tone={s.unreadable_count ? "text-amber-300" : "text-tm-text"} />
                    <Stat label="Duplicate groups" value={s.duplicate_groups} />
                    <Stat label="Unsupported" value={s.unsupported_count} />
                  </div>

                  {analysis.warnings.length > 0 && (
                    <ul className="space-y-1.5">
                      {analysis.warnings.map((w) => (
                        <li key={w} className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5 text-xs text-amber-200">
                          <AlertTriangle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                          {w}
                        </li>
                      ))}
                    </ul>
                  )}

                  <div className={`grid gap-5 ${showImage ? "xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]" : ""}`}>
                    {showImage && (
                      <Overlay scanId={scanId} analysis={analysis} activeId={activeId} onActivate={setActiveId} />
                    )}
                    <div className="space-y-3">
                      {analysis.barcodes.length > 0 ? (
                        <ul className="space-y-3">
                          {analysis.barcodes.map((b, i) => (
                            <BarcodeCard
                              key={b.barcode_id}
                              b={b}
                              index={i}
                              active={activeId === b.barcode_id}
                              onActivate={setActiveId}
                            />
                          ))}
                        </ul>
                      ) : (
                        <EmptyState
                          icon={ScanBarcode}
                          title={analysis.outcome === "unsupported_only" ? "No supported barcode format" : "No barcode could be read"}
                          description="Try a sharper, well-lit photo with the whole barcode in frame and its quiet zones (blank margins) visible."
                        />
                      )}

                      {analysis.duplicates.length > 0 && (
                        <div className="rounded-lg border border-sky-500/30 bg-sky-500/5 p-3 text-xs text-sky-100">
                          <p className="font-medium">Duplicate values</p>
                          <ul className="mt-1 space-y-1">
                            {analysis.duplicates.map((d) => (
                              <li key={d.group_id}>
                                <span className="font-mono">{d.value}</span> ({d.format}) appears {d.count}×. {d.note}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {analysis.unsupported_symbols.length > 0 && (
                        <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3 text-xs text-tm-muted">
                          <p className="font-medium text-tm-text">Other symbols found (not decoded)</p>
                          <ul className="mt-1 space-y-1">
                            {analysis.unsupported_symbols.map((u) => (
                              <li key={u.symbol_id}>
                                {u.format} at x {u.bounding_box.x}, y {u.bounding_box.y}. {u.note}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="space-y-2">
                    <p className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5 text-[11px] text-amber-200">
                      <ShieldAlert aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      {analysis.notice}
                    </p>
                    <details className="rounded-lg border border-tm-border bg-tm-bg/40 px-3 py-2 text-[11px] text-tm-muted">
                      <summary className="cursor-pointer text-tm-text">Method, catalog source and limitations</summary>
                      <p className="mt-2">{analysis.catalog_notice}</p>
                      <p className="mt-2">
                        Preprocessing passes:{" "}
                        {analysis.preprocessing_passes
                          .map((p) => `${PASS_LABEL[p.name] || p.name} (${p.symbols_read})`)
                          .join(", ")}
                        . Pipeline {analysis.engine.pipeline_version}.
                      </p>
                      <ul className="mt-2 list-disc space-y-1 pl-4">
                        {analysis.limitations.map((l) => (
                          <li key={l}>{l}</li>
                        ))}
                      </ul>
                    </details>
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
