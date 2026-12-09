import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, GlobeLock, History, QrCode, ShieldAlert } from "lucide-react";
import CameraCapture from "../components/CameraCapture.jsx";
import EmptyState from "../components/EmptyState.jsx";
import ErrorMessage from "../components/ErrorMessage.jsx";
import FileUpload from "../components/FileUpload.jsx";
import LoadingState from "../components/LoadingState.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { getRecentQrAnalyses, getScans } from "../services/api.js";

// Shared with the Scan Detail page; loaded on demand to keep the main bundle small.
const QrAnalysisPanel = lazy(() => import("../components/QrAnalysisPanel.jsx"));

const BAND_STYLE = {
  Low: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200",
  Medium: "border-amber-500/40 bg-amber-500/10 text-amber-200",
  High: "border-rose-500/40 bg-rose-500/10 text-rose-200",
  Inconclusive: "border-slate-500/40 bg-slate-500/10 text-slate-200",
};

const CHECKS = [
  {
    title: "No automatic opening or fetching",
    detail:
      "Decoded content is shown as text. Links are never fetched, resolved or sent to reputation services; an http(s) link opens only after you confirm, in a new isolated tab.",
  },
  {
    title: "Lookalike, Punycode and homograph domains",
    detail:
      "Internationalized hosts are shown in both forms. Mixed-script and whole-script lookalikes, typosquats and brand names on unrelated domains are flagged against a small curated brand list.",
  },
  {
    title: "Risky link structure",
    detail:
      "Dangerous schemes (javascript:, data:, file:), raw and obfuscated IP hosts, local-network targets, user-info tricks, shorteners, embedded redirects and executable downloads.",
  },
  {
    title: "Payment QR structure only",
    detail:
      "EMVCo payloads are parsed and their CRC-16 is verified; UPI links are parsed. A valid structure never proves who receives the money: confirm the payee in your payment app.",
  },
];

const SUPPORTED = [
  { name: "QR Code", usage: "Standard square QR codes (Model 2)" },
  { name: "Micro QR Code", usage: "Small single-finder codes on labels and parts" },
  { name: "rMQR Code", usage: "Rectangular Micro QR for narrow print areas" },
];

function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export default function QrScannerPage() {
  const [entryMode, setEntryMode] = useState("upload");
  const [activeScanId, setActiveScanId] = useState(null);
  const [autoRunScanId, setAutoRunScanId] = useState(null);
  const [imageScans, setImageScans] = useState([]);
  const [recent, setRecent] = useState(null);
  const [recentError, setRecentError] = useState(null);

  const loadImageScans = useCallback(async () => {
    try {
      const response = await getScans({ inputType: "image", limit: 20 });
      setImageScans(response.scans || []);
    } catch {
      setImageScans([]);
    }
  }, []);

  const loadRecent = useCallback(async () => {
    setRecentError(null);
    try {
      setRecent(await getRecentQrAnalyses(10));
    } catch (err) {
      setRecentError(err.message || "Unable to load recent QR analyses.");
    }
  }, []);

  useEffect(() => {
    loadImageScans();
    loadRecent();
  }, [loadImageScans, loadRecent]);

  const handleUploadSuccess = (res) => {
    if (!res?.scan_id) return;
    setAutoRunScanId(res.scan_id);
    setActiveScanId(res.scan_id);
    loadImageScans();
  };

  const modeButton = (mode, label) => (
    <button
      type="button"
      onClick={() => setEntryMode(mode)}
      className={`rounded-md px-3 py-1 text-xs font-medium transition ${
        entryMode === mode ? "bg-tm-elevated text-tm-text" : "text-tm-muted hover:text-tm-text"
      }`}
    >
      {label}
    </button>
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="QR Code & Phishing Scanner"
        description="Decode QR codes safely and inspect their links, Wi-Fi, contact and payment content for phishing indicators, fully offline."
        badge={<StatusBadge status="connected" label="Phase 13 QR Security Engine Active" />}
      />

      <SectionCard
        title="QR Image Input"
        subtitle="Upload or capture a photo containing QR codes · the original image is stored unchanged and only read"
        action={
          <div role="group" aria-label="QR input method" className="inline-flex rounded-lg border border-tm-border bg-tm-bg p-0.5">
            {modeButton("upload", "Image Upload")}
            {modeButton("camera", "Camera Capture")}
          </div>
        }
      >
        <div className="space-y-4">
          {entryMode === "camera" ? (
            <CameraCapture
              captureLabel="qr_capture"
              onUploadSuccess={handleUploadSuccess}
              onSwitchToUpload={() => setEntryMode("upload")}
            />
          ) : (
            <FileUpload
              allowedExtensions={[".jpg", ".jpeg", ".png"]}
              accept=".jpg,.jpeg,.png"
              maxSizeMb={20}
              helperLabel="JPG, JPEG, or PNG photo or screenshot of a QR code"
              onUploadSuccess={handleUploadSuccess}
            />
          )}
          {imageScans.length > 0 && (
            <label className="flex flex-wrap items-center gap-2 text-xs text-tm-muted">
              <span>Or analyze an existing image scan:</span>
              <select
                value={activeScanId || ""}
                onChange={(e) => {
                  setAutoRunScanId(null);
                  setActiveScanId(e.target.value || null);
                }}
                className="min-w-0 max-w-full rounded-md border border-tm-border bg-tm-bg px-2 py-1 text-xs text-tm-text"
              >
                <option value="">Select an image…</option>
                {imageScans.map((scan) => (
                  <option key={scan.scan_id} value={scan.scan_id}>
                    {scan.original_filename || scan.scan_id} · {formatTime(scan.created_at)}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      </SectionCard>

      {activeScanId && (
        <div className="space-y-2">
          <Suspense fallback={<LoadingState message="Loading QR analysis..." />}>
            <QrAnalysisPanel
              key={activeScanId}
              scanId={activeScanId}
              autoRun={autoRunScanId === activeScanId}
              onAnalyzed={loadRecent}
            />
          </Suspense>
          <Link
            to={`/history/${encodeURIComponent(activeScanId)}`}
            className="inline-flex items-center gap-1 text-xs text-tm-purple-light hover:underline"
          >
            Open full scan details <ArrowRight aria-hidden="true" className="h-3 w-3" />
          </Link>
        </div>
      )}

      <SectionCard title="Recent QR Analyses" subtitle="Latest stored analyses across all image scans">
        {recentError ? (
          <ErrorMessage title="Error loading recent analyses" message={recentError} onRetry={loadRecent} />
        ) : recent === null ? (
          <LoadingState message="Loading recent analyses..." />
        ) : recent.items.length === 0 ? (
          <EmptyState icon={History} title="No QR analyses yet" description="Upload a QR code image above to run the first analysis." />
        ) : (
          <ul className="divide-y divide-tm-border">
            {recent.items.map((item) => (
              <li key={item.analysis_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setAutoRunScanId(null);
                    setActiveScanId(item.scan_id);
                  }}
                  className="min-w-0 text-left"
                >
                  <span className="block truncate font-medium text-tm-text hover:text-tm-purple-light">
                    {item.original_filename || item.scan_id}
                  </span>
                  <span className="text-tm-muted">
                    {formatTime(item.created_at)} · {item.payload_types.length ? item.payload_types.join(", ") : "no decoded content"}
                  </span>
                </button>
                <span className="flex items-center gap-2 text-tm-muted">
                  <span>
                    {item.decoded_count}/{item.total_detected} decoded
                  </span>
                  <span className={`rounded-full border px-2 py-0.5 ${BAND_STYLE[item.band] || BAND_STYLE.Inconclusive}`}>
                    {item.band}
                    {item.score !== null && item.score !== undefined ? ` · ${item.score}` : ""}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </SectionCard>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <SectionCard title="What Is Checked" subtitle="Offline heuristics only">
          <ul className="space-y-2.5">
            {CHECKS.map((c) => (
              <li key={c.title} className="rounded-lg border border-tm-border bg-tm-bg/60 px-3.5 py-2.5">
                <p className="flex items-center gap-2 text-xs font-semibold text-tm-text">
                  <GlobeLock aria-hidden="true" className="h-3.5 w-3.5 text-tm-purple-light" />
                  {c.title}
                </p>
                <p className="mt-1 text-xs text-tm-muted">{c.detail}</p>
              </li>
            ))}
          </ul>
        </SectionCard>

        <SectionCard title="Supported QR Formats" subtitle="Verified write-and-read round trip with zxing-cpp">
          <ul className="space-y-2.5">
            {SUPPORTED.map((fmt) => (
              <li key={fmt.name} className="rounded-lg border border-tm-border bg-tm-bg/60 px-3.5 py-2.5">
                <p className="flex items-center gap-2 text-xs font-semibold text-tm-text">
                  <QrCode aria-hidden="true" className="h-3.5 w-3.5 text-tm-purple-light" />
                  {fmt.name}
                </p>
                <p className="mt-1 text-xs text-tm-muted">{fmt.usage}</p>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-[11px] text-tm-muted">
            QR Code Model 1 could not be verified with the installed library and is not claimed as supported.
          </p>
        </SectionCard>

        <SectionCard title="How to Read the Result" subtitle="A heuristic indicator, not a verdict">
          <div className="space-y-3 text-xs leading-relaxed text-tm-muted">
            <p className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              Each code gets a QR security indicator from 0 to 100: Low 0–29, Medium 30–59, High 60–100. It is a transparent sum
              of triggered indicators, not a probability of fraud. Unreadable or binary codes are Inconclusive.
            </p>
            <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3.5 text-amber-200">
              <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
              <p>
                A Low result does not mean a link or payment is safe: a new phishing site on an unknown domain can trigger no
                indicator. Some legitimate links (shorteners, campaign redirects) can score Medium or High.
              </p>
            </div>
          </div>
        </SectionCard>
      </div>
    </div>
  );
}
