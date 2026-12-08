import { useState } from "react";
import { Camera, GlobeLock, QrCode, ShieldAlert, UploadCloud } from "lucide-react";
import EmptyState from "../components/EmptyState.jsx";
import PageHeader from "../components/PageHeader.jsx";
import RiskBadge from "../components/RiskBadge.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";

const PHISHING_CHECKS = [
  {
    title: "Safe Non-Automatic Inspection",
    detail:
      "Decoded QR destinations are displayed as plain text first and never opened or fetched automatically, preventing SSRF and drive-by redirects.",
  },
  {
    title: "Lookalike & Typosquat Domains",
    detail:
      "Normalizes IDN/Punycode hostnames and flags deceptive homograph characters or brand-impersonation subdomains.",
  },
  {
    title: "URL Shorteners & Raw IP Hosts",
    detail:
      "Highlights shortened links that obscure destinations, raw IPv4/IPv6 URLs, and non-HTTPS or unexpected URI schemes.",
  },
  {
    title: "Payment QR Caution",
    detail:
      "Evaluates payment payload structure without claiming merchant authenticity unless verified directly with the payment provider.",
  },
];

export default function QrScannerPage() {
  const [entryMode, setEntryMode] = useState("upload");

  return (
    <div className="space-y-6">
      <PageHeader
        title="QR Code & Phishing Scanner"
        description="Decode QR payloads safely and inspect embedded URLs, schemes, and payment strings for phishing indicators."
        badge={<StatusBadge status="planned" label="QR Security Engine: Phase 11" />}
      />

      <SectionCard
        title="QR Input Entry Point"
        subtitle="QR decoding and URL phishing inspection will be activated in Phase 11"
        action={
          <div
            role="group"
            aria-label="QR input method preview"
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
              QR Image Upload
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
            title="Live Camera QR Scanning Scheduled for Phase 11"
            description="Browser camera capture (Phase 4) and ZXing-compatible QR payload decoding (Phase 11) are not enabled yet."
          />
        ) : (
          <EmptyState
            icon={UploadCloud}
            title="QR Upload & Decoding Scheduled for Phase 11"
            description="Upload QR screenshots or images once the Phase 11 QR Security Engine is connected. No simulated QR results are generated."
          />
        )}
      </SectionCard>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <SectionCard
          title="URL Security & Phishing Detection"
          subtitle="Planned inspection pipeline"
          className="lg:col-span-2"
        >
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {PHISHING_CHECKS.map((item) => (
              <div
                key={item.title}
                className="rounded-xl border border-tm-border bg-tm-bg/60 p-4"
              >
                <div className="flex items-center gap-2 text-sm font-semibold text-tm-text">
                  <GlobeLock
                    aria-hidden="true"
                    className="h-4 w-4 shrink-0 text-tm-purple-light"
                  />
                  <span>{item.title}</span>
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-tm-muted">
                  {item.detail}
                </p>
              </div>
            ))}
          </div>
        </SectionCard>

        <SectionCard
          title="Risk Category Legend"
          subtitle="Standard TrustMatrix QR scoring bands"
        >
          <ul className="space-y-3 text-xs">
            <li className="flex items-center justify-between gap-2 rounded-lg border border-tm-border bg-tm-bg/60 px-3 py-2.5">
              <RiskBadge score={12} showScore={false} />
              <span className="text-tm-muted">Score 0–29</span>
            </li>
            <li className="flex items-center justify-between gap-2 rounded-lg border border-tm-border bg-tm-bg/60 px-3 py-2.5">
              <RiskBadge score={45} showScore={false} />
              <span className="text-tm-muted">Score 30–59</span>
            </li>
            <li className="flex items-center justify-between gap-2 rounded-lg border border-tm-border bg-tm-bg/60 px-3 py-2.5">
              <RiskBadge score={80} showScore={false} />
              <span className="text-tm-muted">Score 60–100</span>
            </li>
            <li className="flex items-center justify-between gap-2 rounded-lg border border-tm-border bg-tm-bg/60 px-3 py-2.5">
              <StatusBadge status="planned" label="Unknown / Inconclusive" />
              <span className="text-tm-muted">Insufficient signal</span>
            </li>
          </ul>
          <div className="mt-4 flex items-start gap-2 rounded-lg border border-tm-border bg-tm-bg/60 p-3 text-[11px] leading-relaxed text-tm-muted">
            <ShieldAlert
              aria-hidden="true"
              className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300"
            />
            <span>
              Destination links always require explicit user confirmation before
              opening.
            </span>
          </div>
        </SectionCard>
      </div>
    </div>
  );
}
