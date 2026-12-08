import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  Cpu,
  Eraser,
  Layers,
  ScanEye,
  Sparkles,
  UserCheck,
} from "lucide-react";
import CameraCapture from "../components/CameraCapture.jsx";
import FileUpload from "../components/FileUpload.jsx";
import OCRViewer from "../components/OCRViewer.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import { formatFileSize, getScanPreviewUrl, getScans } from "../services/api.js";

const FORENSIC_CAPABILITIES = [
  {
    title: "AI-Generated Image Indicators",
    icon: Sparkles,
    description:
      "Evaluates frequency-domain artifacts, unnatural texture regularity, and metadata markers associated with synthetic image generation.",
  },
  {
    title: "Image Manipulation",
    icon: Cpu,
    description:
      "Checks Error Level Analysis (ELA), JPEG recompression blocks, resampling traces, and localized noise residual inconsistencies.",
  },
  {
    title: "Object Removal Indicators",
    icon: Eraser,
    description:
      "Inspects patch-level continuity and inpainting boundary artifacts where elements may have been erased or patched over.",
  },
  {
    title: "Background Replacement",
    icon: Layers,
    description:
      "Detects edge-matte transitions, lighting/noise mismatches, and compression differences between foreground subjects and backgrounds.",
  },
  {
    title: "Deepfake Indicators",
    icon: UserCheck,
    description:
      "Integrates verified pretrained face-manipulation models in Phase 8 while clearly labeling experimental model boundaries.",
  },
  {
    title: "Suspicious Region Visualization",
    icon: ScanEye,
    description:
      "Displays original and analyzed images side by side with spatial overlays only when backed by genuine forensic signal output.",
  },
];

export default function ImageForensicsPage() {
  const [intakeMode, setIntakeMode] = useState("upload");
  const [uploadResult, setUploadResult] = useState(null);
  const [existingImages, setExistingImages] = useState([]);
  const [selectedExistingId, setSelectedExistingId] = useState("");

  const loadExistingImageScans = useCallback(async () => {
    try {
      const response = await getScans({ inputType: "image", limit: 20 });
      setExistingImages(response.scans || []);
    } catch {
      setExistingImages([]);
    }
  }, []);

  useEffect(() => {
    loadExistingImageScans();
  }, [loadExistingImageScans]);

  const handleUploadSuccess = (res) => {
    setUploadResult(res);
    setSelectedExistingId(res.scan_id);
    loadExistingImageScans();
  };

  const selectedExistingRecord = existingImages.find(
    (item) => item.scan_id === selectedExistingId
  );
  const activeOcrScanId = uploadResult?.scan_id || selectedExistingId || null;
  const activeOcrFilename =
    uploadResult?.original_filename ||
    selectedExistingRecord?.original_filename ||
    "image";

  return (
    <div className="space-y-6">
      <PageHeader
        title="Image Forensics"
        description="Upload JPG, JPEG, PNG images, screenshots, or camera captures for non-destructive OpenCV preprocessing, Bangla/English OCR, and Phase 8 forensic queuing."
        badge={
          <StatusBadge
            status="connected"
            label="Intake & OCR Active · Forensics Engine Phase 8"
          />
        }
      />

      <SectionCard
        title="Image Intake & Preprocessing"
        subtitle="Original images are preserved untouched; OpenCV preprocessing creates a separate working copy"
        action={
          <div
            role="group"
            aria-label="Image intake mode"
            className="inline-flex rounded-lg border border-tm-border bg-tm-bg p-0.5"
          >
            <button
              type="button"
              onClick={() => setIntakeMode("upload")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                intakeMode === "upload"
                  ? "bg-tm-elevated text-tm-text"
                  : "text-tm-muted hover:text-tm-text"
              }`}
            >
              Image Upload
            </button>
            <button
              type="button"
              onClick={() => setIntakeMode("camera")}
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
            captureLabel="forensic_capture"
            onUploadSuccess={handleUploadSuccess}
            onSwitchToUpload={() => setIntakeMode("upload")}
          />
        ) : (
          <FileUpload
            allowedExtensions={[".jpg", ".jpeg", ".png"]}
            accept=".jpg,.jpeg,.png"
            maxSizeMb={20}
            helperLabel="JPG, JPEG, or PNG"
            onUploadSuccess={handleUploadSuccess}
          />
        )}

        {existingImages.length > 0 && (
          <div className="mt-4 flex flex-col sm:flex-row sm:items-center gap-2 border-t border-tm-border pt-4 text-xs">
            <label
              htmlFor="existing-image-scan-select"
              className="font-medium text-tm-muted shrink-0"
            >
              Or select an existing image scan for OCR:
            </label>
            <select
              id="existing-image-scan-select"
              value={selectedExistingId}
              onChange={(event) => {
                const nextId = event.target.value;
                setSelectedExistingId(nextId);
                if (uploadResult && uploadResult.scan_id !== nextId) {
                  setUploadResult(null);
                }
              }}
              className="flex-1 rounded-lg border border-tm-border bg-tm-bg px-3 py-1.5 text-xs text-tm-text focus:border-tm-purple focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple/40"
            >
              <option value="">Select a stored image scan...</option>
              {existingImages.map((item) => (
                <option key={item.scan_id} value={item.scan_id}>
                  {item.original_filename || "Untitled image"} ({item.scan_id.slice(0, 8)}…)
                </option>
              ))}
            </select>
          </div>
        )}
      </SectionCard>

      {uploadResult && (
        <SectionCard
          title="Uploaded Image & Preprocessed Copy"
          subtitle="Side-by-side comparison of unaltered upload vs. OpenCV preprocessed copy (no synthetic forensic heatmaps)"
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
            <p>{uploadResult.message}</p>
          </div>

          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs mb-5">
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <dt className="text-tm-muted">Scan ID</dt>
              <dd className="mt-1 font-mono text-tm-purple-light break-all">
                {uploadResult.scan_id}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <dt className="text-tm-muted">Filename &amp; Size</dt>
              <dd className="mt-1 font-medium text-tm-text truncate">
                {uploadResult.original_filename} ·{" "}
                {formatFileSize(uploadResult.size_bytes)}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <dt className="text-tm-muted">Status</dt>
              <dd className="mt-1.5">
                <StatusBadge status={uploadResult.status} />
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <dt className="text-tm-muted">Preprocessing</dt>
              <dd className="mt-1 font-medium capitalize text-tm-text">
                {uploadResult.preprocessing_status}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3 sm:col-span-2 lg:col-span-4">
              <dt className="text-tm-muted">SHA-256 Digest</dt>
              <dd className="mt-1 font-mono text-tm-text break-all">
                {uploadResult.sha256}
              </dd>
            </div>
          </dl>

          {uploadResult.has_original_preview && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3">
                <p className="mb-2 text-xs font-semibold text-tm-text">
                  Original Uploaded Image (Unaltered)
                </p>
                <img
                  src={getScanPreviewUrl(uploadResult.scan_id, "original")}
                  alt={`Original upload ${uploadResult.original_filename}`}
                  className="mx-auto max-h-72 w-auto rounded-md object-contain"
                />
              </div>

              {uploadResult.has_processed_preview && (
                <div className="rounded-xl border border-tm-border bg-tm-sidebar p-3">
                  <p className="mb-2 text-xs font-semibold text-tm-text">
                    Preprocessed Working Copy (
                    {uploadResult.preprocessing_details?.method || "OpenCV"})
                  </p>
                  <img
                    src={getScanPreviewUrl(uploadResult.scan_id, "processed")}
                    alt={`Preprocessed copy of ${uploadResult.original_filename}`}
                    className="mx-auto max-h-72 w-auto rounded-md object-contain"
                  />
                </div>
              )}
            </div>
          )}

          {uploadResult.preprocessing_details?.note && (
            <p className="mt-3 text-xs leading-relaxed text-tm-muted">
              <strong className="text-tm-text">Note: </strong>
              {uploadResult.preprocessing_details.note}
            </p>
          )}
        </SectionCard>
      )}

      {activeOcrScanId && (
        <OCRViewer
          key={activeOcrScanId}
          scanId={activeOcrScanId}
          filename={activeOcrFilename}
          showForceOcr={false}
        />
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {FORENSIC_CAPABILITIES.map((item) => {
          const Icon = item.icon;
          return (
            <SectionCard
              key={item.title}
              title={item.title}
              action={<StatusBadge status="planned" label="Phase 8" />}
            >
              <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg border border-tm-purple/30 bg-tm-purple/10 text-tm-purple-light">
                <Icon aria-hidden="true" className="h-4 w-4" />
              </div>
              <p className="text-xs leading-relaxed text-tm-muted">
                {item.description}
              </p>
            </SectionCard>
          );
        })}
      </div>
    </div>
  );
}
