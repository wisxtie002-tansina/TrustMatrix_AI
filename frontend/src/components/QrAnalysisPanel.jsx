import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  ExternalLink,
  EyeOff,
  History,
  Info,
  Link2,
  QrCode,
  RefreshCw,
  ShieldAlert,
  X,
} from "lucide-react";
import EmptyState from "./EmptyState.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import LoadingState from "./LoadingState.jsx";
import SectionCard from "./SectionCard.jsx";
import { getQrAnalysis, getQrAnalysisById, getScanPreviewUrl, runQrAnalysis } from "../services/api.js";

const BAND_THEME = {
  Low: { stroke: "#34d399", cls: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200" },
  Medium: { stroke: "#fbbf24", cls: "border-amber-500/40 bg-amber-500/10 text-amber-200" },
  High: { stroke: "#fb7185", cls: "border-rose-500/40 bg-rose-500/10 text-rose-200" },
  Inconclusive: { stroke: "#94a3b8", cls: "border-slate-500/40 bg-slate-500/10 text-slate-200" },
};

const SEVERITY_THEME = {
  high: "border-rose-500/40 bg-rose-500/10 text-rose-200",
  medium: "border-amber-500/40 bg-amber-500/10 text-amber-200",
  low: "border-sky-500/40 bg-sky-500/10 text-sky-200",
  info: "border-tm-border bg-tm-elevated text-tm-muted",
};

const TYPE_LABEL = {
  url: "Web link",
  wifi: "Wi-Fi network",
  email: "Email",
  phone: "Phone call",
  sms: "SMS message",
  geo: "Location",
  contact: "Contact card",
  calendar: "Calendar event",
  otp_secret: "Authenticator secret",
  crypto_payment: "Crypto payment",
  emvco_payment: "EMVCo payment",
  upi_payment: "UPI payment",
  text: "Plain text",
  binary: "Binary data",
};

const MASKED_LABEL = {
  wifi_password: "Wi-Fi password",
  otp_secret: "authenticator secret",
  url_secrets: "secrets in link",
  contact_details: "contact details",
  payment_account_identifiers: "payment account identifiers",
};

const PASS_LABEL = {
  original: "original",
  contrast_enhanced: "contrast enhanced",
  upscaled_2x: "upscaled 2×",
  binarized_otsu: "binarized",
  denoised_sharpened: "denoised + sharpened",
};

function humanize(key) {
  const text = key.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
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

function renderValue(value) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.length ? value.map((v) => (typeof v === "object" ? JSON.stringify(v) : v)).join(", ") : "—";
  if (typeof value === "object") {
    return Object.entries(value)
      .map(([k, v]) => `${humanize(k)}: ${v ?? "—"}`)
      .join(" · ");
  }
  return String(value);
}

export function BandBadge({ band, score }) {
  const theme = BAND_THEME[band] || BAND_THEME.Inconclusive;
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${theme.cls}`}>
      {band}
      {score !== null && score !== undefined ? ` · ${score}/100` : ""}
    </span>
  );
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
          alt="Analyzed image with detected QR code positions outlined"
          className="block h-auto w-full"
          onError={() => setFailed(true)}
        />
        <svg
          viewBox={`0 0 ${width} ${height}`}
          preserveAspectRatio="none"
          className="absolute inset-0 h-full w-full"
          role="img"
          aria-label={`${analysis.qr_codes.length} detected QR code outline(s)`}
        >
          {analysis.qr_codes.map((q, i) => {
            const theme = BAND_THEME[q.band] || BAND_THEME.Inconclusive;
            const active = activeId === q.qr_id;
            return (
              <g key={q.qr_id} onMouseEnter={() => onActivate(q.qr_id)} onMouseLeave={() => onActivate(null)} className="cursor-pointer">
                <polygon
                  points={points(q.polygon)}
                  fill={active ? `${theme.stroke}40` : `${theme.stroke}1f`}
                  stroke={theme.stroke}
                  strokeWidth={active ? 4 : 2.5}
                  strokeDasharray={q.decode_status === "unreadable" ? "8 6" : undefined}
                  vectorEffect="non-scaling-stroke"
                />
                <text
                  x={q.bounding_box.x + 4}
                  y={Math.max(q.bounding_box.y - 6, 14)}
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
        {Object.entries(BAND_THEME).map(([key, t]) => (
          <span key={key} className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: t.stroke }} />
            {key}
          </span>
        ))}
        <span>dashed: unreadable</span>
        <span>
          {width} × {height} px
        </span>
      </figcaption>
    </figure>
  );
}

/**
 * Explicit confirmation before a decoded http(s) link is opened. Nothing is fetched by TrustMatrix:
 * the link only opens in a new, isolated browser tab (noopener, noreferrer) after the user confirms.
 */
function OpenLinkDialog({ target, onClose }) {
  const cancelRef = useRef(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const { url, qr } = target;
  const warnings = qr.indicators.filter((i) => i.severity === "high" || i.severity === "medium");
  const needsAck = qr.band === "High" || qr.band === "Medium";
  const idn = url.host_unicode && url.host_ascii && url.host_unicode !== url.host_ascii;

  useEffect(() => {
    const previous = document.activeElement;
    cancelRef.current?.focus();
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      if (previous && typeof previous.focus === "function") previous.focus();
    };
  }, [onClose]);

  const open = () => {
    window.open(url.openable_url, "_blank", "noopener,noreferrer");
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="qr-open-title"
        aria-describedby="qr-open-desc"
        className="w-full max-w-lg space-y-4 rounded-xl border border-tm-border bg-tm-card p-5 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3">
          <h2 id="qr-open-title" className="flex items-center gap-2 text-sm font-semibold text-tm-text">
            <ShieldAlert aria-hidden="true" className="h-4 w-4 text-amber-300" />
            Open this link from QR code {qr.qr_id}?
          </h2>
          <button type="button" onClick={onClose} className="rounded p-1 text-tm-muted hover:text-tm-text" aria-label="Close dialog">
            <X aria-hidden="true" className="h-4 w-4" />
          </button>
        </div>
        <div id="qr-open-desc" className="space-y-3 text-xs text-tm-muted">
          <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
            <p className="text-[10px] uppercase tracking-wide">You will be taken to the host</p>
            <p className="mt-1 break-all font-mono text-base font-semibold text-tm-text">{url.host_ascii || "—"}</p>
            {idn && (
              <p className="mt-1 text-amber-200">
                Displayed as <span className="font-mono">{url.host_unicode}</span>: internationalized characters can imitate other
                domains. The address above is the one your browser will actually contact.
              </p>
            )}
            <p className="mt-2 text-[10px] uppercase tracking-wide">Full link</p>
            <p className="mt-1 break-all font-mono text-tm-text">{url.openable_url}</p>
          </div>
          <div className="flex items-center gap-2">
            <BandBadge band={qr.band} score={qr.score} />
            <span>QR security indicator (heuristic, not a probability)</span>
          </div>
          {warnings.length > 0 && (
            <ul className="space-y-1">
              {warnings.map((w) => (
                <li key={w.indicator_id} className={`rounded-md border px-2 py-1 ${SEVERITY_THEME[w.severity]}`}>
                  {w.title}
                </li>
              ))}
            </ul>
          )}
          <p>
            TrustMatrix has not visited, fetched or resolved this link and cannot tell what the site contains. Only continue if
            you trust the source of this QR code. Never enter passwords, OTP codes or payment details on a site reached from a QR
            code you are unsure about.
          </p>
          {needsAck && (
            <label className="flex items-start gap-2 text-tm-text">
              <input type="checkbox" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} className="mt-0.5" />
              <span>I have reviewed the warnings above and still want to open this link.</span>
            </label>
          )}
        </div>
        <div className="flex justify-end gap-2">
          <button
            ref={cancelRef}
            type="button"
            onClick={onClose}
            className="rounded-lg border border-tm-border bg-tm-elevated px-3.5 py-2 text-xs font-medium text-tm-text hover:bg-tm-bg"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={open}
            disabled={needsAck && !acknowledged}
            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3.5 py-2 text-xs font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-40"
          >
            Open in new tab <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}

function IndicatorList({ indicators }) {
  if (!indicators.length) {
    return <p className="text-xs text-tm-muted">No risk indicators were triggered by the offline checks.</p>;
  }
  return (
    <ul className="space-y-2">
      {indicators.map((ind) => (
        <li key={ind.indicator_id} className={`rounded-lg border p-2.5 text-xs ${SEVERITY_THEME[ind.severity]}`}>
          <p className="flex flex-wrap items-center gap-2 font-medium">
            <span className="uppercase tracking-wide text-[10px]">{ind.severity}</span>
            <span>{ind.title}</span>
            {ind.points > 0 && <span className="font-normal opacity-80">+{ind.points}</span>}
            {ind.occurrences > 1 && <span className="font-normal opacity-80">· seen {ind.occurrences}×</span>}
          </p>
          <p className="mt-1 break-words font-mono text-[11px] opacity-90">{ind.evidence}</p>
          <p className="mt-1 text-[11px] opacity-90">{ind.explanation}</p>
          {ind.limitation && <p className="mt-1 text-[11px] italic opacity-75">Limitation: {ind.limitation}</p>}
        </li>
      ))}
    </ul>
  );
}

function QrCard({ q, index, active, onActivate, onOpen }) {
  const theme = BAND_THEME[q.band] || BAND_THEME.Inconclusive;
  const details = Object.entries(q.details || {}).filter(([k]) => k !== "authenticity_note");
  const authenticity = q.details?.authenticity_note;
  return (
    <li
      tabIndex={0}
      onMouseEnter={() => onActivate(q.qr_id)}
      onMouseLeave={() => onActivate(null)}
      onFocus={() => onActivate(q.qr_id)}
      onBlur={() => onActivate(null)}
      className={`space-y-3 rounded-lg border bg-tm-bg/60 p-3.5 outline-none transition ${
        active ? "border-tm-purple/60 ring-1 ring-tm-purple/40" : "border-tm-border"
      }`}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="flex flex-wrap items-center gap-2 text-xs">
          <span className="flex h-5 w-5 items-center justify-center rounded-full bg-tm-elevated text-[11px] font-semibold text-tm-text">
            {index + 1}
          </span>
          <span className="rounded-md border border-tm-border bg-tm-elevated px-2 py-0.5 font-semibold text-tm-text">{q.format}</span>
          {q.payload_type && (
            <span className="rounded-md border border-tm-border bg-tm-elevated px-2 py-0.5 text-tm-text">
              {TYPE_LABEL[q.payload_type] || q.payload_type}
            </span>
          )}
          <BandBadge band={q.band} score={q.score} />
          {q.duplicate_group_id && (
            <span className="rounded-md border border-sky-500/40 bg-sky-500/10 px-2 py-0.5 text-sky-200">
              Duplicate · {q.duplicate_group_id}
            </span>
          )}
        </p>
        <p className="text-right text-[11px] text-tm-muted">
          x {q.bounding_box.x}, y {q.bounding_box.y} · {q.bounding_box.width} × {q.bounding_box.height} px
          {q.rotation_degrees ? ` · ${q.rotation_degrees}°` : ""}
          {q.error_correction_level ? ` · EC ${q.error_correction_level}` : ""}
          {q.version ? ` · v${q.version}` : ""}
        </p>
      </div>

      {q.decode_status === "unreadable" ? (
        <p className={`rounded-lg border p-2.5 text-xs ${theme.cls}`}>
          <AlertTriangle aria-hidden="true" className="mr-1 inline h-3.5 w-3.5" />
          {q.decoder_note} No content could be read, so this code is Inconclusive.
        </p>
      ) : (
        <>
          <div className="rounded-lg border border-tm-border bg-tm-bg p-2.5">
            <p className="text-[10px] uppercase tracking-wide text-tm-muted">
              Decoded content (shown as text — links are not opened) · {q.payload_length} bytes
            </p>
            {q.display_payload ? (
              <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all font-mono text-xs text-tm-text">{q.display_payload}</pre>
            ) : (
              <p className="mt-1 text-xs text-tm-muted">Binary content is not displayed.</p>
            )}
            {q.masked_fields.length > 0 && (
              <p className="mt-1.5 flex items-center gap-1 text-[11px] text-tm-muted">
                <EyeOff aria-hidden="true" className="h-3 w-3" />
                Masked and never stored: {q.masked_fields.map((f) => MASKED_LABEL[f] || humanize(f)).join(", ")}
              </p>
            )}
          </div>

          {details.length > 0 && (
            <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 text-xs sm:grid-cols-2">
              {details.map(([key, value]) => (
                <div key={key} className="min-w-0">
                  <dt className="text-[10px] uppercase tracking-wide text-tm-muted">{humanize(key)}</dt>
                  <dd className="break-words text-tm-text">{renderValue(value)}</dd>
                </div>
              ))}
            </dl>
          )}

          {authenticity && (
            <p className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5 text-[11px] text-amber-200">
              <ShieldAlert aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              {authenticity}
            </p>
          )}

          {q.urls.length > 0 && (
            <ul className="space-y-1.5">
              {q.urls.map((u, i) => (
                <li key={`${u.source}-${i}`} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-tm-border bg-tm-bg/40 px-2.5 py-2 text-xs">
                  <span className="min-w-0">
                    <span className="flex items-center gap-1.5 text-tm-muted">
                      <Link2 aria-hidden="true" className="h-3.5 w-3.5" />
                      Host: <span className="break-all font-mono text-tm-text">{u.host_ascii || "—"}</span>
                      {u.host_unicode && u.host_unicode !== u.host_ascii && (
                        <span className="break-all text-amber-200">(shown as {u.host_unicode})</span>
                      )}
                    </span>
                    {u.open_blocked_reason && <span className="mt-0.5 block text-[11px] text-tm-muted">{u.open_blocked_reason}</span>}
                  </span>
                  {u.openable_url && (
                    <button
                      type="button"
                      onClick={() => onOpen({ url: u, qr: q })}
                      className="inline-flex items-center gap-1 rounded-md border border-tm-border bg-tm-elevated px-2.5 py-1 text-[11px] text-tm-text hover:border-amber-500/40"
                    >
                      Open link… <ExternalLink aria-hidden="true" className="h-3 w-3" />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}

          <IndicatorList indicators={q.indicators} />
        </>
      )}
      <p className="text-[11px] text-tm-muted">Read by: {q.detected_in_passes.map((p) => PASS_LABEL[p] || p).join(", ")}</p>
    </li>
  );
}

export default function QrAnalysisPanel({ scanId, autoRun = false, onAnalyzed, showImage = true }) {
  const [data, setData] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);
  const [isRunning, setIsRunning] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [isSwitching, setIsSwitching] = useState(false);
  const [reused, setReused] = useState(false);
  const [activeId, setActiveId] = useState(null);
  const [openTarget, setOpenTarget] = useState(null);
  const autoRanFor = useRef(null);
  // Kept in a ref so an inline callback from the parent never re-triggers loading.
  const onAnalyzedRef = useRef(onAnalyzed);
  useEffect(() => {
    onAnalyzedRef.current = onAnalyzed;
  }, [onAnalyzed]);
  const closeDialog = useCallback(() => setOpenTarget(null), []);

  const run = useCallback(async () => {
    if (!scanId) return;
    setIsRunning(true);
    setActionError(null);
    try {
      const result = await runQrAnalysis(scanId);
      setReused(Boolean(result.reused_existing));
      setAnalysis(result);
      setData(await getQrAnalysis(scanId));
      onAnalyzedRef.current?.(result);
    } catch (err) {
      setActionError(err.message || "QR analysis failed.");
    } finally {
      setIsRunning(false);
    }
  }, [scanId]);

  const load = useCallback(async () => {
    if (!scanId) return;
    setIsLoading(true);
    setError(null);
    try {
      const payload = await getQrAnalysis(scanId);
      setData(payload);
      setAnalysis(payload.analysis);
      if (autoRun && !payload.analysis && autoRanFor.current !== scanId) {
        autoRanFor.current = scanId;
        run();
      }
    } catch (err) {
      setError(err.message || "Unable to load QR analysis.");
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
      setAnalysis(await getQrAnalysisById(scanId, analysisId));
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
      title="QR Code Security Analysis"
      subtitle="Phase 13 · offline QR decoding, payload classification, phishing indicators and payment-QR checks"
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
            {isRunning ? "Analyzing…" : analysis ? "Re-analyze" : "Analyze QR Codes"}
          </button>
        )
      }
    >
      {isLoading ? (
        <LoadingState message="Loading QR analysis..." />
      ) : error ? (
        <ErrorMessage title="Error loading QR analysis" message={error} onRetry={load} />
      ) : (
        <div className="space-y-5">
          {actionError && <ErrorMessage title="QR analysis failed" message={actionError} onRetry={run} />}
          {isRunning && !analysis ? (
            <LoadingState message="Decoding QR codes and checking their content offline..." />
          ) : !analysis ? (
            <EmptyState
              icon={QrCode}
              title="No QR analysis yet"
              description="Analyze QR Codes decodes every QR code in this image and checks its content offline. Links are never opened or fetched, and the uploaded image is only read."
            />
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-tm-border bg-tm-bg/40 px-3 py-2 text-[11px] text-tm-muted">
                <span className="flex flex-wrap items-center gap-2">
                  <QrCode aria-hidden="true" className="h-3.5 w-3.5 text-tm-purple-light" />
                  {isLatest ? "Latest analysis" : "Historical analysis"} · {formatTime(analysis.created_at)} · {analysis.engine.name}{" "}
                  {analysis.engine.version} · method {analysis.method_version}
                  {reused && isLatest && <span className="text-tm-text">· same image and results — stored analysis reused</span>}
                </span>
                {history.length > 0 && (
                  <label className="flex items-center gap-1.5">
                    <History aria-hidden="true" className="h-3.5 w-3.5" />
                    <span className="sr-only">QR analysis history</span>
                    <select
                      value={analysis.analysis_id}
                      disabled={isSwitching}
                      onChange={(e) => handleSelect(e.target.value)}
                      className="rounded-md border border-tm-border bg-tm-bg px-2 py-1 text-[11px] text-tm-text"
                    >
                      {history.map((h, i) => (
                        <option key={h.analysis_id} value={h.analysis_id}>
                          {i === 0 ? "Latest · " : ""}
                          {formatTime(h.created_at)} · {h.band}
                          {h.score !== null && h.score !== undefined ? ` ${h.score}` : ""} · {h.total_detected} code(s)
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
                  <div className="flex flex-wrap items-center gap-3">
                    <BandBadge band={analysis.overall.band} score={analysis.overall.score} />
                    <p className="flex items-start gap-2 text-sm text-tm-text">
                      <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light" />
                      {analysis.message}
                    </p>
                  </div>
                  <p className="text-[11px] text-tm-muted">{analysis.overall.score_label}</p>

                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
                    <Stat label="Detected" value={s.total_detected} />
                    <Stat label="Decoded" value={s.decoded_count} />
                    <Stat label="Unreadable" value={s.unreadable_count} tone={s.unreadable_count ? "text-amber-300" : "text-tm-text"} />
                    <Stat label="High" value={s.by_band.High || 0} tone={s.by_band.High ? "text-rose-300" : "text-tm-text"} />
                    <Stat label="Medium" value={s.by_band.Medium || 0} tone={s.by_band.Medium ? "text-amber-300" : "text-tm-text"} />
                    <Stat label="Duplicate groups" value={s.duplicate_groups} />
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
                    {showImage && <Overlay scanId={scanId} analysis={analysis} activeId={activeId} onActivate={setActiveId} />}
                    <div className="space-y-3">
                      {analysis.qr_codes.length > 0 ? (
                        <ul className="space-y-3">
                          {analysis.qr_codes.map((q, i) => (
                            <QrCard key={q.qr_id} q={q} index={i} active={activeId === q.qr_id} onActivate={setActiveId} onOpen={setOpenTarget} />
                          ))}
                        </ul>
                      ) : (
                        <EmptyState
                          icon={QrCode}
                          title="No QR code could be found"
                          description="Try a sharper, well-lit photo with the whole QR code in frame and a blank margin around it. The result is Inconclusive, not safe."
                        />
                      )}

                      {analysis.duplicates.length > 0 && (
                        <div className="rounded-lg border border-sky-500/30 bg-sky-500/5 p-3 text-xs text-sky-100">
                          <p className="font-medium">Identical QR codes</p>
                          <ul className="mt-1 space-y-1">
                            {analysis.duplicates.map((d) => (
                              <li key={d.group_id}>
                                {d.qr_ids.join(", ")} carry the same content ({d.count}×). {d.note}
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
                      {analysis.safety_notice}
                    </p>
                    <details className="rounded-lg border border-tm-border bg-tm-bg/40 px-3 py-2 text-[11px] text-tm-muted">
                      <summary className="cursor-pointer text-tm-text">Method, scoring and limitations</summary>
                      <p className="mt-2">{analysis.notice}</p>
                      <p className="mt-2">
                        Preprocessing passes:{" "}
                        {analysis.preprocessing_passes.map((p) => `${PASS_LABEL[p.name] || p.name} (${p.symbols_read})`).join(", ")}.
                        Pipeline {analysis.engine.pipeline_version} · URL rules {analysis.url_rules_version}.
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
      {openTarget && <OpenLinkDialog target={openTarget} onClose={closeDialog} />}
    </SectionCard>
  );
}
