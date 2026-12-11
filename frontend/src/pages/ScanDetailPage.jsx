import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, FileQuestion, RefreshCw } from "lucide-react";
import EmptyState from "../components/EmptyState.jsx";
import ErrorMessage from "../components/ErrorMessage.jsx";
import ForensicsSummary from "../components/ForensicsSummary.jsx";
import ImageForensicsSummary from "../components/ImageForensicsSummary.jsx";
import LoadingState from "../components/LoadingState.jsx";
import OCRViewer from "../components/OCRViewer.jsx";
import PageHeader from "../components/PageHeader.jsx";
import RiskBadge from "../components/RiskBadge.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import TextDetectionPanel from "../components/TextDetectionPanel.jsx";
import {
  formatFileSize,
  getScanById,
  getScanFiles,
  getScanPreviewUrl,
} from "../services/api.js";

// Loaded on demand to keep the main bundle below Vite's chunk-size warning threshold.
const IntelligenceReportPanel = lazy(() => import("../components/IntelligenceReportPanel.jsx"));
const RiskAssessmentPanel = lazy(() => import("../components/RiskAssessmentPanel.jsx"));
const BarcodeAnalysisPanel = lazy(() => import("../components/BarcodeAnalysisPanel.jsx"));
const QrAnalysisPanel = lazy(() => import("../components/QrAnalysisPanel.jsx"));
const UnifiedScanOverview = lazy(() => import("../components/UnifiedScanOverview.jsx"));

function formatFullTimestamp(isoString) {
  if (!isoString) return "—";
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export default function ScanDetailPage() {
  const { scanId } = useParams();
  const [scan, setScan] = useState(null);
  const [files, setFiles] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState(null);
  const [intelligenceRefresh, setIntelligenceRefresh] = useState(0);

  const loadScanDetail = useCallback(async () => {
    setIsLoading(true);
    setNotFound(false);
    setError(null);
    try {
      const scanData = await getScanById(scanId);
      setScan(scanData);
      try {
        const fileList = await getScanFiles(scanId);
        setFiles(fileList);
      } catch {
        setFiles([]);
      }
    } catch (err) {
      if (err.status === 404) {
        setNotFound(true);
      } else {
        setError(err.message || "Failed to fetch scan details.");
      }
    } finally {
      setIsLoading(false);
    }
  }, [scanId]);

  useEffect(() => {
    loadScanDetail();
  }, [loadScanDetail]);

  const primaryFile = files[0] || null;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Scan Record Details"
        description="Stored scan and safe file metadata retrieved directly from MongoDB."
        actions={
          <>
            <Link
              to="/history"
              className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-card px-3.5 py-2 text-xs font-medium text-tm-text transition hover:bg-tm-elevated"
            >
              <ArrowLeft aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Back to History</span>
            </Link>
            {!notFound && (
              <button
                type="button"
                onClick={loadScanDetail}
                disabled={isLoading}
                className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-card px-3.5 py-2 text-xs font-medium text-tm-text transition hover:bg-tm-elevated disabled:opacity-60"
              >
                <RefreshCw
                  aria-hidden="true"
                  className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
                />
                <span>Refresh</span>
              </button>
            )}
          </>
        }
      />

      {isLoading ? (
        <LoadingState message="Loading scan record from MongoDB..." />
      ) : notFound ? (
        <SectionCard>
          <EmptyState
            icon={FileQuestion}
            title="Scan Record Not Found (404)"
            description={`No scan record with ID "${scanId}" exists in the trustmatrix database.`}
            action={
              <Link
                to="/history"
                className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3.5 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25"
              >
                <ArrowLeft aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Return to Scan History</span>
              </Link>
            }
          />
        </SectionCard>
      ) : error ? (
        <ErrorMessage
          title="Error loading scan record"
          message={error}
          onRetry={loadScanDetail}
        />
      ) : (
        scan && (
          <>
            <SectionCard
              title="Record Summary"
              subtitle="Actual fields stored in MongoDB without synthetic evidence"
            >
              <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-4 sm:col-span-2">
                  <dt className="text-xs font-medium text-tm-muted">Scan ID</dt>
                  <dd className="mt-1.5 font-mono text-xs sm:text-sm text-tm-text break-all">
                    {scan.scan_id}
                  </dd>
                </div>

                <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-4 sm:col-span-2">
                  <dt className="text-xs font-medium text-tm-muted">Filename</dt>
                  <dd className="mt-1.5 text-sm font-medium text-tm-text break-words">
                    {scan.original_filename || "Untitled input"}
                  </dd>
                </div>

                <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-4">
                  <dt className="text-xs font-medium text-tm-muted">
                    Input Type
                  </dt>
                  <dd className="mt-1.5 text-sm font-medium capitalize text-tm-text">
                    {scan.input_type}
                  </dd>
                </div>

                <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-4">
                  <dt className="text-xs font-medium text-tm-muted">Status</dt>
                  <dd className="mt-2">
                    <StatusBadge status={scan.status} />
                  </dd>
                </div>

                <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-4">
                  <dt className="text-xs font-medium text-tm-muted">
                    Risk Score
                  </dt>
                  <dd className="mt-2">
                    <RiskBadge score={scan.risk_score} />
                  </dd>
                </div>

                <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-4">
                  <dt className="text-xs font-medium text-tm-muted">
                    Confidence Level
                  </dt>
                  <dd className="mt-1.5 text-sm font-medium capitalize text-tm-text">
                    {scan.confidence_level || "Not yet evaluated"}
                  </dd>
                </div>

                <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-4 sm:col-span-2">
                  <dt className="text-xs font-medium text-tm-muted">
                    Created Date
                  </dt>
                  <dd className="mt-1.5 text-sm text-tm-text">
                    {formatFullTimestamp(scan.created_at)}
                  </dd>
                </div>

                <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-4 sm:col-span-2">
                  <dt className="text-xs font-medium text-tm-muted">
                    Updated Date
                  </dt>
                  <dd className="mt-1.5 text-sm text-tm-text">
                    {formatFullTimestamp(scan.updated_at)}
                  </dd>
                </div>
              </dl>
            </SectionCard>

            {primaryFile && (
              <SectionCard
                title="Verified File & Integrity Metadata"
                subtitle="Safe metadata from trustmatrix.scan_files (server filesystem paths are never exposed)"
              >
                <dl className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4 text-xs">
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
                    <dt className="text-tm-muted">Detected MIME Type</dt>
                    <dd className="mt-1 font-mono text-tm-text break-all">
                      {primaryFile.detected_content_type}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
                    <dt className="text-tm-muted">File Size</dt>
                    <dd className="mt-1 font-medium text-tm-text">
                      {formatFileSize(primaryFile.size_bytes)} (
                      {primaryFile.size_bytes.toLocaleString()} B)
                    </dd>
                  </div>
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
                    <dt className="text-tm-muted">Intake Source</dt>
                    <dd className="mt-1 font-medium capitalize text-tm-text">
                      {primaryFile.source}
                    </dd>
                  </div>
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
                    <dt className="text-tm-muted">Preprocessing Status</dt>
                    <dd className="mt-1 font-medium capitalize text-tm-text">
                      {primaryFile.preprocessing_status}
                    </dd>
                  </div>
                  {primaryFile.word_count !== null &&
                    primaryFile.word_count !== undefined && (
                      <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5 sm:col-span-2">
                        <dt className="text-tm-muted">Text Statistics</dt>
                        <dd className="mt-1 font-medium text-tm-text">
                          {primaryFile.word_count.toLocaleString()} words ·{" "}
                          {(primaryFile.character_count || 0).toLocaleString()}{" "}
                          characters
                        </dd>
                      </div>
                    )}
                  <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5 sm:col-span-2 lg:col-span-4">
                    <dt className="text-tm-muted">SHA-256 Digest</dt>
                    <dd className="mt-1 font-mono text-tm-text break-all">
                      {primaryFile.sha256}
                    </dd>
                  </div>
                </dl>

                {primaryFile.has_original_preview && (
                  <div className="mt-5 grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3">
                      <p className="mb-2 text-xs font-semibold text-tm-text">
                        Original Uploaded Image
                      </p>
                      <img
                        src={getScanPreviewUrl(scan.scan_id, "original")}
                        alt={`Original image for ${scan.original_filename}`}
                        className="mx-auto max-h-72 w-auto rounded-md object-contain"
                      />
                    </div>
                    {primaryFile.has_processed_preview && (
                      <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3">
                        <p className="mb-2 text-xs font-semibold text-tm-text">
                          Preprocessed Copy (
                          {primaryFile.preprocessing_details?.method ||
                            "OpenCV"}
                          )
                        </p>
                        <img
                          src={getScanPreviewUrl(scan.scan_id, "processed")}
                          alt={`Preprocessed copy for ${scan.original_filename}`}
                          className="mx-auto max-h-72 w-auto rounded-md object-contain"
                        />
                      </div>
                    )}
                  </div>
                )}

                {primaryFile.preprocessing_details?.note && (
                  <p className="mt-3 text-xs text-tm-muted">
                    <strong className="text-tm-text">Preprocessing Note: </strong>
                    {primaryFile.preprocessing_details.note}
                  </p>
                )}
              </SectionCard>
            )}

            <Suspense fallback={<LoadingState message="Loading unified overview..." />}>
              <UnifiedScanOverview key={`overview-${scan.scan_id}-${intelligenceRefresh}`} scanId={scan.scan_id} />
            </Suspense>

            {(scan.input_type === "document" || scan.input_type === "image") && (
              <OCRViewer
                key={`ocr-${scan.scan_id}`}
                scanId={scan.scan_id}
                filename={scan.original_filename || "scan"}
                showForceOcr={scan.input_type === "document"}
              />
            )}

            {scan.input_type === "document" && (
              <ForensicsSummary
                key={`forensics-${scan.scan_id}`}
                scanId={scan.scan_id}
              />
            )}

            {scan.input_type === "image" && (
              <ImageForensicsSummary
                key={`img-forensics-${scan.scan_id}`}
                scanId={scan.scan_id}
                filename={scan.original_filename || "image"}
              />
            )}

            {scan.input_type === "image" && (
              <Suspense fallback={<LoadingState message="Loading barcode analysis..." />}>
                <BarcodeAnalysisPanel key={`barcode-${scan.scan_id}`} scanId={scan.scan_id} />
              </Suspense>
            )}

            {scan.input_type === "image" && (
              <Suspense fallback={<LoadingState message="Loading QR analysis..." />}>
                <QrAnalysisPanel key={`qr-${scan.scan_id}`} scanId={scan.scan_id} />
              </Suspense>
            )}

            {["text", "document", "image"].includes(scan.input_type) && (
              <TextDetectionPanel
                key={`text-det-${scan.scan_id}`}
                scanId={scan.scan_id}
                inputType={scan.input_type}
              />
            )}

            {["text", "document", "image"].includes(scan.input_type) && (
              <Suspense fallback={<LoadingState message="Loading intelligence report..." />}>
                <IntelligenceReportPanel
                  key={`intelligence-${scan.scan_id}-${intelligenceRefresh}`}
                  scanId={scan.scan_id}
                />
              </Suspense>
            )}

            {["text", "document", "image"].includes(scan.input_type) && (
              <Suspense fallback={<LoadingState message="Loading risk assessment..." />}>
                <RiskAssessmentPanel
                  key={`risk-${scan.scan_id}`}
                  scanId={scan.scan_id}
                  onReportGenerated={() => setIntelligenceRefresh((n) => n + 1)}
                />
              </Suspense>
            )}
          </>
        )
      )}
    </div>
  );
}
