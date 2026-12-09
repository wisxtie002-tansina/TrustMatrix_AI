import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  History,
  PackageSearch,
  ScanBarcode,
  ShieldAlert,
} from "lucide-react";
import CameraCapture from "../components/CameraCapture.jsx";
import EmptyState from "../components/EmptyState.jsx";
import ErrorMessage from "../components/ErrorMessage.jsx";
import FileUpload from "../components/FileUpload.jsx";
import LoadingState from "../components/LoadingState.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { getRecentBarcodeAnalyses, getScans } from "../services/api.js";

// Shared with the Scan Detail page; loaded on demand to keep the main bundle small.
const BarcodeAnalysisPanel = lazy(() => import("../components/BarcodeAnalysisPanel.jsx"));

const SUPPORTED_FORMATS = [
  { name: "EAN-13", usage: "International retail products (13-digit GS1 number)", decoded: true },
  { name: "UPC-A", usage: "North American retail items (12-digit GS1 number)", decoded: true },
  { name: "Code 128", usage: "Logistics, shipping, serial and lot labels (free-form data)", decoded: true },
  { name: "QR, EAN-8, UPC-E, Code 39 and others", usage: "Located and named, but their content is not decoded here", decoded: false },
];

const OUTCOME_LABEL = {
  all_valid: "All valid",
  mixed: "Some invalid",
  none_valid: "None valid",
  none_found: "No barcode read",
  unsupported_only: "Unsupported only",
};

function formatTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? "—"
    : d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

export default function BarcodeScannerPage() {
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
      setRecent(await getRecentBarcodeAnalyses(10));
    } catch (err) {
      setRecentError(err.message || "Unable to load recent barcode analyses.");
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
        title="Barcode Scanner"
        description="Decode EAN-13, UPC-A and Code 128 barcodes, validate their check digits, and look up valid product numbers in a public product catalog."
        badge={<StatusBadge status="connected" label="Phase 12 Barcode Engine Active" />}
      />

      <SectionCard
        title="Barcode Image Input"
        subtitle="Upload or capture a photo of a barcode label · the original image is stored unchanged and only read"
        action={
          <div role="group" aria-label="Barcode input method" className="inline-flex rounded-lg border border-tm-border bg-tm-bg p-0.5">
            {modeButton("upload", "Image Upload")}
            {modeButton("camera", "Camera Capture")}
          </div>
        }
      >
        <div className="space-y-4">
          {entryMode === "camera" ? (
            <CameraCapture
              captureLabel="barcode_capture"
              onUploadSuccess={handleUploadSuccess}
              onSwitchToUpload={() => setEntryMode("upload")}
            />
          ) : (
            <FileUpload
              allowedExtensions={[".jpg", ".jpeg", ".png"]}
              accept=".jpg,.jpeg,.png"
              maxSizeMb={20}
              helperLabel="JPG, JPEG, or PNG photo of a barcode"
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
          <Suspense fallback={<LoadingState message="Loading barcode analysis..." />}>
            <BarcodeAnalysisPanel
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

      <SectionCard title="Recent Barcode Analyses" subtitle="Latest stored analyses across all image scans">
        {recentError ? (
          <ErrorMessage title="Error loading recent analyses" message={recentError} onRetry={loadRecent} />
        ) : recent === null ? (
          <LoadingState message="Loading recent analyses..." />
        ) : recent.items.length === 0 ? (
          <EmptyState icon={History} title="No barcode analyses yet" description="Upload a barcode image above to run the first analysis." />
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
                    {formatTime(item.created_at)} · {item.formats.length ? item.formats.join(", ") : "no supported format"}
                  </span>
                </button>
                <span className="flex items-center gap-2 text-tm-muted">
                  <span>
                    {item.valid_count}/{item.total_detected} valid
                  </span>
                  <span className="rounded-md border border-tm-border bg-tm-elevated px-2 py-0.5 text-tm-text">
                    {OUTCOME_LABEL[item.outcome] || item.outcome}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </SectionCard>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <SectionCard title="Supported Barcode Formats" subtitle="Decoded by zxing-cpp with preprocessing for difficult images">
          <ul className="space-y-2.5">
            {SUPPORTED_FORMATS.map((fmt) => (
              <li key={fmt.name} className="rounded-lg border border-tm-border bg-tm-bg/60 px-3.5 py-2.5">
                <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
                  <ScanBarcode aria-hidden="true" className={`h-3.5 w-3.5 ${fmt.decoded ? "text-tm-purple-light" : "text-tm-muted"}`} />
                  <span>{fmt.name}</span>
                  {!fmt.decoded && <span className="font-normal text-tm-muted">· detected only</span>}
                </div>
                <p className="mt-1 text-xs text-tm-muted">{fmt.usage}</p>
              </li>
            ))}
          </ul>
        </SectionCard>

        <SectionCard title="Checksum Validation" subtitle="Check digits are verified, never assumed">
          <div className="space-y-3 text-xs leading-relaxed text-tm-muted">
            <div className="flex items-start gap-2.5 rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <CheckCircle2 aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-emerald-300" />
              <p>
                <code className="text-tm-text">EAN-13</code> and <code className="text-tm-text">UPC-A</code> check digits are
                recomputed independently with the GS1 modulo-10 rule. <code className="text-tm-text">Code 128</code> check
                characters are verified by the decoder.
              </p>
            </div>
            <p className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              Barcodes that fail validation are marked invalid and are never looked up in the product catalog.
            </p>
          </div>
        </SectionCard>

        <SectionCard title="Product Lookup & Authenticity Caveat" subtitle="How to read catalog results">
          <div className="space-y-3 text-xs leading-relaxed text-tm-muted">
            <div className="flex items-start gap-2.5 rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <PackageSearch aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light" />
              <p>
                Valid EAN-13 and UPC-A numbers are looked up in Open Food Facts, a community-maintained open database. Only
                fields the catalog provides are shown; missing fields are labelled as unavailable.
              </p>
            </div>
            <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3.5 text-amber-200">
              <ShieldAlert aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
              <p>
                A valid barcode or catalog match never proves physical product authenticity (barcodes can be copied), and a
                missing public listing does not prove a product is counterfeit.
              </p>
            </div>
          </div>
        </SectionCard>
      </div>
    </div>
  );
}
