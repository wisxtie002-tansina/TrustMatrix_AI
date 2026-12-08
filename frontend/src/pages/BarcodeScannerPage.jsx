import { useState } from "react";
import {
  Camera,
  CheckCircle2,
  PackageSearch,
  ScanBarcode,
  ShieldAlert,
  UploadCloud,
} from "lucide-react";
import EmptyState from "../components/EmptyState.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";

const SUPPORTED_FORMATS = [
  { name: "EAN-13", usage: "International retail products (13-digit GS1)" },
  { name: "UPC-A", usage: "North American retail items (12-digit)" },
  { name: "Code 128", usage: "High-density logistics, shipping, and serial labels" },
  { name: "EAN-8 & Code 39", usage: "Compact packaging and industrial asset tags" },
];

export default function BarcodeScannerPage() {
  const [entryMode, setEntryMode] = useState("upload");

  return (
    <div className="space-y-6">
      <PageHeader
        title="Barcode Scanner"
        description="Decode 1D retail and logistics barcodes, validate modulo check digits, and cross-check public product catalogs."
        badge={<StatusBadge status="planned" label="Barcode Engine: Phase 12" />}
      />

      <SectionCard
        title="Barcode Input Entry Point"
        subtitle="Barcode decoding and catalog lookup will be activated in Phase 12"
        action={
          <div
            role="group"
            aria-label="Barcode input method preview"
            className="inline-flex rounded-lg border border-tm-border bg-tm-bg p-0.5"
          >
            <button
              type="button"
              onClick={() => setEntryMode("upload")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                entryMode === "upload"
                  ? "bg-tm-elevated text-tm-text"
                  : "text-tm-muted hover:text-tm-text"
              }`}
            >
              Barcode Image Upload
            </button>
            <button
              type="button"
              onClick={() => setEntryMode("camera")}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                entryMode === "camera"
                  ? "bg-tm-elevated text-tm-text"
                  : "text-tm-muted hover:text-tm-text"
              }`}
            >
              Camera Scan
            </button>
          </div>
        }
      >
        {entryMode === "camera" ? (
          <EmptyState
            icon={Camera}
            title="Camera Barcode Scanning Scheduled for Phase 12"
            description="Live camera capture (Phase 4) and 1D barcode decoding (Phase 12) will be connected in upcoming phases."
          />
        ) : (
          <EmptyState
            icon={UploadCloud}
            title="Barcode Upload & Lookup Scheduled for Phase 12"
            description="Upload product label images once the Phase 12 Barcode Security Engine is implemented. No fabricated product records are returned."
          />
        )}
      </SectionCard>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <SectionCard
          title="Supported Barcode Formats"
          subtitle="Formats targeted by the Phase 12 decoder"
        >
          <ul className="space-y-2.5">
            {SUPPORTED_FORMATS.map((fmt) => (
              <li
                key={fmt.name}
                className="rounded-lg border border-tm-border bg-tm-bg/60 px-3.5 py-2.5"
              >
                <div className="flex items-center gap-2 text-xs font-semibold text-tm-text">
                  <ScanBarcode
                    aria-hidden="true"
                    className="h-3.5 w-3.5 text-tm-purple-light"
                  />
                  <span>{fmt.name}</span>
                </div>
                <p className="mt-1 text-xs text-tm-muted">{fmt.usage}</p>
              </li>
            ))}
          </ul>
        </SectionCard>

        <SectionCard
          title="Checksum Validation"
          subtitle="Mathematical check-digit verification"
        >
          <div className="space-y-3 text-xs leading-relaxed text-tm-muted">
            <div className="flex items-start gap-2.5 rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <CheckCircle2
                aria-hidden="true"
                className="mt-0.5 h-4 w-4 shrink-0 text-emerald-300"
              />
              <p>
                GS1 retail formats (<code className="text-tm-text">EAN-13</code>,{" "}
                <code className="text-tm-text">UPC-A</code>,{" "}
                <code className="text-tm-text">EAN-8</code>) include a weighted
                modulo-10 check digit to detect malformed or mistyped numbers.
              </p>
            </div>
            <p className="rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              Barcodes failing checksum verification are flagged immediately as
              structurally invalid before querying external catalogs.
            </p>
          </div>
        </SectionCard>

        <SectionCard
          title="Product Lookup & Authenticity Caveat"
          subtitle="Evidence interpretation rules"
        >
          <div className="space-y-3 text-xs leading-relaxed text-tm-muted">
            <div className="flex items-start gap-2.5 rounded-lg border border-tm-border bg-tm-bg/60 p-3.5">
              <PackageSearch
                aria-hidden="true"
                className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light"
              />
              <p>
                Phase 12 queries open product catalogs to retrieve registered
                brand and item metadata when available.
              </p>
            </div>
            <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 p-3.5 text-amber-200">
              <ShieldAlert
                aria-hidden="true"
                className="mt-0.5 h-4 w-4 shrink-0 text-amber-300"
              />
              <p>
                A valid barcode or catalog match never proves physical product
                authenticity (barcodes can be copied), and a missing public
                listing does not prove a product is counterfeit.
              </p>
            </div>
          </div>
        </SectionCard>
      </div>
    </div>
  );
}
