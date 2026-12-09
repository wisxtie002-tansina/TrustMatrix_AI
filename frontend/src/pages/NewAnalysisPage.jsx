import { Link } from "react-router-dom";
import {
  AlignLeft,
  ArrowRight,
  Camera,
  FileText,
  Info,
  QrCode,
  ScanBarcode,
  ScanEye,
} from "lucide-react";
import PageHeader from "../components/PageHeader.jsx";
import StatusBadge from "../components/StatusBadge.jsx";

const ANALYSIS_OPTIONS = [
  {
    title: "Document Analysis",
    description:
      "Upload PDF, DOCX, and scanned documents for magic-byte validation, SHA-256 hashing, and upcoming OCR & forensic inspection.",
    path: "/analysis/document",
    icon: FileText,
    phase: "Intake Active",
    status: "connected",
  },
  {
    title: "Image Analysis",
    description:
      "Upload JPG/PNG images and screenshots for OpenCV preprocessing and upcoming pixel-level manipulation checks.",
    path: "/analysis/image",
    icon: ScanEye,
    phase: "Intake Active",
    status: "connected",
  },
  {
    title: "Text Analysis",
    description:
      "Analyze Bangla, English, and mixed-language passages with NLP stylometry, repetition profiling, ML classification, and Explainable AI.",
    path: "/analysis/text",
    icon: AlignLeft,
    phase: "Active (Phase 7)",
    status: "connected",
  },
  {
    title: "Camera Scan",
    description:
      "Capture physical documents, IDs, or labels directly through your browser camera with OpenCV perspective and contrast preprocessing.",
    path: "/analysis/document?source=camera",
    icon: Camera,
    phase: "Intake Active",
    status: "connected",
  },
  {
    title: "QR Code Scan",
    description:
      "Safely decode QR payloads without opening links automatically, checking URLs for phishing patterns, lookalike domains, and IP hosts.",
    path: "/tools/qr",
    icon: QrCode,
    phase: "Active (Phase 13)",
    status: "connected",
  },
  {
    title: "Barcode Scan",
    description:
      "Decode EAN-13, UPC-A, and Code 128 barcodes, verify check digits, and query public product catalogs with clear authenticity caveats.",
    path: "/tools/barcode",
    icon: ScanBarcode,
    phase: "Active (Phase 12)",
    status: "connected",
  },
];

export default function NewAnalysisPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Start New Analysis"
        description="Select an inspection workflow below to view its workspace interface and supported forensic capabilities."
      />

      <div className="flex items-start gap-3 rounded-xl border border-tm-border bg-tm-card p-4">
        <Info
          aria-hidden="true"
          className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light"
        />
        <p className="text-xs leading-relaxed text-tm-muted">
          <strong className="font-semibold text-tm-text">
            Phase 4 Multi-Input System Active:{" "}
          </strong>
          Document uploads (PDF, DOCX), image uploads (JPG, PNG), browser camera
          capture, OpenCV preprocessing, and bilingual text submissions are now
          connected directly to MongoDB. OCR and AI forensic modules arrive in
          Phases 5–12.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {ANALYSIS_OPTIONS.map((item) => {
          const Icon = item.icon;
          return (
            <article
              key={item.title}
              className="flex flex-col justify-between rounded-xl border border-tm-border bg-tm-card p-5 transition hover:border-tm-purple/45"
            >
              <div>
                <div className="flex items-center justify-between gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-tm-purple/30 bg-tm-purple/10 text-tm-purple-light">
                    <Icon aria-hidden="true" className="h-5 w-5" />
                  </div>
                  <StatusBadge status={item.status || "planned"} label={item.phase} />
                </div>

                <h2 className="mt-4 text-base font-semibold text-tm-text">
                  {item.title}
                </h2>
                <p className="mt-1.5 text-xs leading-relaxed text-tm-muted">
                  {item.description}
                </p>
              </div>

              <div className="mt-5 pt-4 border-t border-tm-border">
                <Link
                  to={item.path}
                  className="inline-flex w-full items-center justify-between rounded-lg border border-tm-border bg-tm-elevated px-3.5 py-2 text-xs font-medium text-tm-text transition hover:border-tm-purple/50 hover:text-tm-purple-light focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
                >
                  <span>Open Workspace</span>
                  <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
                </Link>
              </div>
            </article>
          );
        })}
      </div>
    </div>
  );
}
