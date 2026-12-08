import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowRight,
  BookOpenCheck,
  CheckCircle2,
  FileCode2,
  FileSearch,
  FileSpreadsheet,
  FileText,
  Languages,
  Layers,
} from "lucide-react";
import CameraCapture from "../components/CameraCapture.jsx";
import FileUpload from "../components/FileUpload.jsx";
import ForensicsSummary from "../components/ForensicsSummary.jsx";
import OCRViewer from "../components/OCRViewer.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import TextDetectionPanel from "../components/TextDetectionPanel.jsx";
import { formatFileSize } from "../services/api.js";

const DOCUMENT_CAPABILITIES = [
  {
    title: "PDF Analysis",
    icon: FileText,
    phase: "Active (Phase 6)",
    status: "connected",
    points: [
      "Producer, creator, author, and creation/modification timestamp inspection",
      "Incremental revision detection, embedded attachments, and annotations",
      "Font inventory, font-size consistency, and hidden text layer checks",
    ],
  },
  {
    title: "DOCX Analysis",
    icon: FileCode2,
    phase: "Active (Phase 6)",
    status: "connected",
    points: [
      "Core XML properties, author revision history, and timestamps",
      "Tracked changes, reviewer comments, and style/font discrepancy checks",
      "Embedded media inspection without executing document macros",
    ],
  },
  {
    title: "Scanned Document Processing",
    icon: FileSpreadsheet,
    phase: "Active (Phases 4–6)",
    status: "connected",
    points: [
      "OpenCV rotation, perspective correction, denoising, and contrast tuning",
      "Comparison between native PDF text streams and rendered page OCR",
      "Safe SHA-256 hashing and magic-byte file signature verification",
    ],
  },
  {
    title: "Bangla & English OCR Capabilities",
    icon: Languages,
    phase: "Active (Phase 5)",
    status: "connected",
    points: [
      "Printed English, printed Bangla, and mixed Bangla-English recognition",
      "Page-level OCR confidence reporting with low-confidence warnings",
      "Separate clearly labeled adapter for experimental handwriting recognition",
    ],
  },
  {
    title: "Metadata Analysis",
    icon: FileSearch,
    phase: "Active (Phase 6)",
    status: "connected",
    points: [
      "Structured page-level evidence items with severity and detection method",
      "Missing or edited metadata treated as context, never automatic proof of fraud",
      "Cryptographic signature fields reported accurately without unverified claims",
    ],
  },
  {
    title: "Multi-Page Analysis",
    icon: Layers,
    phase: "Active (Phases 5–6)",
    status: "connected",
    points: [
      "Page-by-page rendering via PyMuPDF for multi-page PDFs",
      "Per-page findings stored in MongoDB page_analyses and ocr_results collections",
      "Cross-page font and layout consistency comparison",
    ],
  },
];

export default function DocumentAnalysisPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const intakeMode =
    searchParams.get("source") === "camera" ? "camera" : "upload";
  const [uploadResult, setUploadResult] = useState(null);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Document Analysis"
        description="Upload PDF, DOCX, scanned documents, screenshots, or camera captures for validated SHA-256 intake and MongoDB queuing."
        badge={
          <StatusBadge
            status="connected"
            label="Upload, Camera, OCR & Document Forensics Active"
          />
        }
      />

      <SectionCard
        title="Document Intake Workspace"
        subtitle="Files are verified by magic-byte signature, hashed with SHA-256, and stored outside public directories"
        action={
          <div
            role="group"
            aria-label="Document intake mode"
            className="inline-flex rounded-lg border border-tm-border bg-tm-bg p-0.5"
          >
            <button
              type="button"
              onClick={() => setSearchParams({})}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                intakeMode === "upload"
                  ? "bg-tm-elevated text-tm-text"
                  : "text-tm-muted hover:text-tm-text"
              }`}
            >
              File Upload
            </button>
            <button
              type="button"
              onClick={() => setSearchParams({ source: "camera" })}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                intakeMode === "camera"
                  ? "bg-tm-elevated text-tm-text"
                  : "text-tm-muted hover:text-tm-text"
              }`}
            >
              Camera Capture
            </button>
          </div>
        }
      >
        {intakeMode === "camera" ? (
          <CameraCapture
            captureLabel="document_scan"
            onUploadSuccess={(res) => setUploadResult(res)}
            onSwitchToUpload={() => setSearchParams({})}
          />
        ) : (
          <FileUpload
            allowedExtensions={[".pdf", ".docx", ".jpg", ".jpeg", ".png"]}
            accept=".pdf,.docx,.jpg,.jpeg,.png"
            maxSizeMb={20}
            helperLabel="PDF, DOCX, JPG, JPEG, or PNG"
            onUploadSuccess={(res) => setUploadResult(res)}
          />
        )}
      </SectionCard>

      {uploadResult && (
        <SectionCard
          title="Document Intake Confirmation"
          subtitle="Persisted in MongoDB trustmatrix.scans and trustmatrix.scan_files"
          action={
            <Link
              to={`/history/${encodeURIComponent(uploadResult.scan_id)}`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3 py-1.5 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25"
            >
              <span>Open Scan Record</span>
              <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
            </Link>
          }
        >
          <div className="mb-4 flex items-start gap-2.5 rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3.5 text-xs leading-relaxed text-emerald-200">
            <CheckCircle2
              aria-hidden="true"
              className="mt-0.5 h-4 w-4 shrink-0 text-emerald-300"
            />
            <p>
              Your document has been securely received. AI and OCR analysis will
              be available in subsequent processing stages.
            </p>
          </div>

          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 text-xs">
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <dt className="text-tm-muted">Scan ID</dt>
              <dd className="mt-1 font-mono text-tm-purple-light break-all">
                {uploadResult.scan_id}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <dt className="text-tm-muted">Filename</dt>
              <dd className="mt-1 font-medium text-tm-text break-words">
                {uploadResult.original_filename}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <dt className="text-tm-muted">Status</dt>
              <dd className="mt-1.5">
                <StatusBadge status={uploadResult.status} />
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <dt className="text-tm-muted">Detected File Type</dt>
              <dd className="mt-1 font-mono text-tm-text break-all">
                {uploadResult.detected_content_type} ({uploadResult.extension})
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <dt className="text-tm-muted">File Size</dt>
              <dd className="mt-1 font-medium text-tm-text">
                {formatFileSize(uploadResult.size_bytes)} (
                {uploadResult.size_bytes.toLocaleString()} bytes)
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <dt className="text-tm-muted">Intake Source</dt>
              <dd className="mt-1 font-medium capitalize text-tm-text">
                {uploadResult.source}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5 sm:col-span-2 lg:col-span-3">
              <dt className="text-tm-muted">SHA-256 Digest</dt>
              <dd className="mt-1 font-mono text-tm-text break-all">
                {uploadResult.sha256}
              </dd>
            </div>
          </dl>

          {uploadResult.preprocessing_details && (
            <p className="mt-3 text-xs text-tm-muted">
              <strong className="text-tm-text">Preprocessing Note: </strong>
              {uploadResult.preprocessing_details.note}
            </p>
          )}
        </SectionCard>
      )}

      {uploadResult && (
        <OCRViewer
          key={`ocr-${uploadResult.scan_id}`}
          scanId={uploadResult.scan_id}
          filename={uploadResult.original_filename}
          showForceOcr={true}
        />
      )}

      {uploadResult &&
        uploadResult.input_type === "document" && (
          <ForensicsSummary
            key={`forensics-${uploadResult.scan_id}`}
            scanId={uploadResult.scan_id}
          />
        )}

      {uploadResult && (
        <TextDetectionPanel
          key={`text-det-${uploadResult.scan_id}`}
          scanId={uploadResult.scan_id}
          inputType={uploadResult.input_type}
        />
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {DOCUMENT_CAPABILITIES.map((cap) => {
          const Icon = cap.icon;
          return (
            <SectionCard
              key={cap.title}
              title={cap.title}
              action={
                <StatusBadge
                  status={cap.status || "planned"}
                  label={cap.phase}
                />
              }
            >
              <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg border border-tm-purple/30 bg-tm-purple/10 text-tm-purple-light">
                <Icon aria-hidden="true" className="h-4 w-4" />
              </div>
              <ul className="space-y-2 text-xs leading-relaxed text-tm-muted">
                {cap.points.map((point) => (
                  <li key={point} className="flex items-start gap-2">
                    <BookOpenCheck
                      aria-hidden="true"
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 text-tm-purple-light"
                    />
                    <span>{point}</span>
                  </li>
                ))}
              </ul>
            </SectionCard>
          );
        })}
      </div>
    </div>
  );
}
