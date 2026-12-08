import { useCallback, useEffect, useState } from "react";
import { useOutletContext } from "react-router-dom";
import {
  Languages,
  Microscope,
  Palette,
  RefreshCw,
  Server,
  Wrench,
} from "lucide-react";
import ErrorMessage from "../components/ErrorMessage.jsx";
import ModelStatusCard from "../components/ModelStatusCard.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import {
  API_BASE_URL,
  getForensicsHealth,
  getOcrHealth,
} from "../services/api.js";

const TECH_STACK = [
  { layer: "Frontend Framework", value: "React 19 (JavaScript JSX) + Vite 6" },
  { layer: "Styling & Icons", value: "Tailwind CSS v4 (@tailwindcss/vite) + Lucide React" },
  { layer: "Routing & Charts", value: "React Router + Recharts" },
  { layer: "Backend Framework", value: "Python 3.13 + FastAPI + Pydantic v2" },
  { layer: "Primary Database", value: "MongoDB 8 + Synchronous PyMongo" },
  { layer: "Development Ports", value: "Frontend :5185 | Backend :8000" },
];

const THEME_SWATCHES = [
  { label: "Background", hex: "#0B0D14" },
  { label: "Sidebar", hex: "#10121C" },
  { label: "Card Surface", hex: "#151827" },
  { label: "Elevated Surface", hex: "#1B1F30" },
  { label: "Border", hex: "#292D40" },
  { label: "Primary Purple", hex: "#8B5CF6" },
  { label: "Secondary Purple", hex: "#A78BFA" },
];

export default function SettingsPage() {
  const { healthState, refreshHealth } = useOutletContext();
  const [ocrHealth, setOcrHealth] = useState(null);
  const [ocrLoading, setOcrLoading] = useState(true);
  const [ocrError, setOcrError] = useState(null);
  const [forensicsHealth, setForensicsHealth] = useState(null);
  const [forensicsLoading, setForensicsLoading] = useState(true);
  const [forensicsError, setForensicsError] = useState(null);

  const loadOcrHealth = useCallback(async () => {
    setOcrLoading(true);
    setOcrError(null);
    try {
      const data = await getOcrHealth();
      setOcrHealth(data);
    } catch (err) {
      setOcrError(err.message || "Unable to query OCR diagnostics.");
    } finally {
      setOcrLoading(false);
    }
  }, []);

  const loadForensicsHealth = useCallback(async () => {
    setForensicsLoading(true);
    setForensicsError(null);
    try {
      const data = await getForensicsHealth();
      setForensicsHealth(data);
    } catch (err) {
      setForensicsError(
        err.message || "Unable to query Document Forensics diagnostics."
      );
    } finally {
      setForensicsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOcrHealth();
    loadForensicsHealth();
  }, [loadOcrHealth, loadForensicsHealth]);

  const handleRefreshAll = () => {
    refreshHealth();
    loadOcrHealth();
    loadForensicsHealth();
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title="Application Settings & Diagnostics"
        description="Read-only environment status, OCR engine readiness, public endpoint configuration, and technology specifications. Sensitive backend credentials are never exposed."
        actions={
          <button
            type="button"
            onClick={handleRefreshAll}
            disabled={healthState.isChecking || ocrLoading}
            className="inline-flex items-center gap-2 rounded-lg border border-tm-border bg-tm-card px-3.5 py-2 text-xs font-medium text-tm-text transition hover:bg-tm-elevated disabled:opacity-60 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
          >
            <RefreshCw
              aria-hidden="true"
              className={`h-3.5 w-3.5 ${healthState.isChecking || ocrLoading ? "animate-spin" : ""}`}
            />
            <span>Verify Connection</span>
          </button>
        }
      />

      {healthState.error && (
        <ErrorMessage
          title="System connectivity issue"
          message={healthState.error}
          onRetry={refreshHealth}
        />
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <SectionCard
          title="Runtime & Connectivity"
          subtitle="Live status reported by GET /api/v1/health"
        >
          <div className="mb-3 flex items-center gap-2 text-xs font-medium text-tm-purple-light">
            <Server aria-hidden="true" className="h-4 w-4" />
            <span>Public Connection Telemetry</span>
          </div>

          <dl className="divide-y divide-tm-border text-sm">
            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">Application Name</dt>
              <dd className="font-medium text-tm-text">
                {healthState.application}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">Version</dt>
              <dd className="font-mono text-xs text-tm-purple-light">
                {healthState.version}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">Frontend API URL</dt>
              <dd className="font-mono text-xs text-tm-text break-all">
                {API_BASE_URL}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">Backend Connection</dt>
              <dd>
                <StatusBadge
                  status={
                    healthState.isChecking ? "checking" : healthState.backend
                  }
                />
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">MongoDB Connection</dt>
              <dd>
                <StatusBadge
                  status={
                    healthState.isChecking ? "checking" : healthState.database
                  }
                />
              </dd>
            </div>
            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">Last Checked</dt>
              <dd className="text-xs text-tm-muted">
                {healthState.lastChecked || "Checking..."}
              </dd>
            </div>
          </dl>
        </SectionCard>

        <SectionCard
          title="Technology Stack"
          subtitle="Verified architecture for TrustMatrix AI"
        >
          <div className="mb-3 flex items-center gap-2 text-xs font-medium text-tm-purple-light">
            <Wrench aria-hidden="true" className="h-4 w-4" />
            <span>Active Stack Components</span>
          </div>

          <dl className="divide-y divide-tm-border text-sm">
            {TECH_STACK.map((row) => (
              <div
                key={row.layer}
                className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-1 py-3"
              >
                <dt className="text-xs text-tm-muted">{row.layer}</dt>
                <dd className="text-xs font-medium text-tm-text">{row.value}</dd>
              </div>
            ))}
          </dl>
        </SectionCard>
      </div>

      <SectionCard
        title="OCR Engine & Language Models"
        subtitle="Live diagnostics reported by GET /api/v1/ocr/health"
      >
        <div className="mb-3 flex items-center gap-2 text-xs font-medium text-tm-purple-light">
          <Languages aria-hidden="true" className="h-4 w-4" />
          <span>Tesseract 5 Printed OCR &amp; Experimental Handwriting Status</span>
        </div>

        {ocrError ? (
          <ErrorMessage
            title="OCR diagnostics unavailable"
            message={ocrError}
            onRetry={loadOcrHealth}
          />
        ) : (
          <dl className="divide-y divide-tm-border text-sm">
            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">Tesseract Binary</dt>
              <dd className="flex items-center gap-2">
                {ocrHealth?.tesseract_version && (
                  <span className="font-mono text-xs text-tm-muted">
                    v{ocrHealth.tesseract_version}
                  </span>
                )}
                <StatusBadge
                  status={
                    ocrLoading
                      ? "checking"
                      : ocrHealth?.tesseract_available
                      ? "connected"
                      : "disconnected"
                  }
                  label={
                    ocrLoading
                      ? "Checking"
                      : ocrHealth?.tesseract_available
                      ? "Available"
                      : "Missing"
                  }
                />
              </dd>
            </div>

            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">
                Bengali Model (ben.traineddata)
              </dt>
              <dd>
                <StatusBadge
                  status={
                    ocrLoading
                      ? "checking"
                      : ocrHealth?.bengali_model_available
                      ? "connected"
                      : "disconnected"
                  }
                  label={
                    ocrLoading
                      ? "Checking"
                      : ocrHealth?.bengali_model_available
                      ? "Available"
                      : "Missing"
                  }
                />
              </dd>
            </div>

            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">
                English Model (eng.traineddata)
              </dt>
              <dd>
                <StatusBadge
                  status={
                    ocrLoading
                      ? "checking"
                      : ocrHealth?.english_model_available
                      ? "connected"
                      : "disconnected"
                  }
                  label={
                    ocrLoading
                      ? "Checking"
                      : ocrHealth?.english_model_available
                      ? "Available"
                      : "Missing"
                  }
                />
              </dd>
            </div>

            <div className="flex items-center justify-between gap-4 py-3">
              <dt className="text-xs text-tm-muted">Active Traineddata Variant</dt>
              <dd className="font-mono text-xs text-tm-text">
                {ocrHealth?.tessdata_variant || "—"}
              </dd>
            </div>

            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 py-3">
              <dt className="text-xs text-tm-muted">
                Handwriting OCR Adapter (Experimental)
              </dt>
              <dd className="flex flex-col sm:items-end gap-1">
                <StatusBadge
                  status="planned"
                  label={
                    ocrHealth?.handwriting?.available
                      ? "Experimental Ready"
                      : "Experimental — Not Configured"
                  }
                />
                {ocrHealth?.handwriting?.license && (
                  <span className="text-[11px] text-tm-muted text-left sm:text-right">
                    Candidate: {ocrHealth.handwriting.candidate_model} ·{" "}
                    {ocrHealth.handwriting.license}
                  </span>
                )}
              </dd>
            </div>
          </dl>
        )}
      </SectionCard>

      <SectionCard
        title="PDF & DOCX Document Forensics Engine"
        subtitle="Live diagnostics reported by GET /api/v1/forensics/health"
      >
        <div className="mb-3 flex items-center gap-2 text-xs font-medium text-tm-purple-light">
          <Microscope aria-hidden="true" className="h-4 w-4" />
          <span>
            Rule-Based Metadata, Font, Layout, Revision &amp; Cryptographic
            Signature Analyzers
          </span>
        </div>

        {forensicsError ? (
          <ErrorMessage
            title="Forensics diagnostics unavailable"
            message={forensicsError}
            onRetry={loadForensicsHealth}
          />
        ) : (
          <dl className="divide-y divide-tm-border text-sm">
            {[
              ["PyMuPDF Engine", forensicsHealth?.dependencies?.pymupdf],
              ["pikepdf Object & XMP Parser", forensicsHealth?.dependencies?.pikepdf],
              ["python-docx OOXML Reader", forensicsHealth?.dependencies?.python_docx],
              ["lxml Safe XML Parser", forensicsHealth?.dependencies?.lxml],
              ["pyHanko Cryptographic Verifier", forensicsHealth?.dependencies?.pyhanko],
            ].map(([label, dep]) => (
              <div
                key={label}
                className="flex items-center justify-between gap-4 py-3"
              >
                <dt className="text-xs text-tm-muted">{label}</dt>
                <dd className="flex items-center gap-2">
                  {dep?.version && (
                    <span className="font-mono text-xs text-tm-muted">
                      v{dep.version}
                    </span>
                  )}
                  <StatusBadge
                    status={
                      forensicsLoading
                        ? "checking"
                        : dep?.available
                        ? "connected"
                        : "disconnected"
                    }
                    label={
                      forensicsLoading
                        ? "Checking"
                        : dep?.available
                        ? "Available"
                        : "Missing"
                    }
                  />
                </dd>
              </div>
            ))}
          </dl>
        )}
      </SectionCard>

      <SectionCard
        title="Bangla & English AI Text Detection Engine (Phase 7)"
        subtitle="Live diagnostics reported by GET /api/v1/text-detection/health"
      >
        <ModelStatusCard compact={false} />
      </SectionCard>

      <SectionCard
        title="Current Theme"
        subtitle="TrustMatrix AI Dark Security Palette (color-scheme: dark)"
      >
        <div className="mb-3 flex items-center gap-2 text-xs font-medium text-tm-purple-light">
          <Palette aria-hidden="true" className="h-4 w-4" />
          <span>Active Design Tokens</span>
        </div>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
          {THEME_SWATCHES.map((swatch) => (
            <div
              key={swatch.hex}
              className="rounded-lg border border-tm-border bg-tm-bg p-2.5"
            >
              <div
                className="h-9 w-full rounded-md border border-white/10"
                style={{ backgroundColor: swatch.hex }}
              />
              <p className="mt-2 text-xs font-medium text-tm-text truncate">
                {swatch.label}
              </p>
              <p className="font-mono text-[11px] text-tm-muted">{swatch.hex}</p>
            </div>
          ))}
        </div>
      </SectionCard>
    </div>
  );
}
