import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlignLeft,
  ArrowRight,
  CheckCircle2,
  Eraser,
  FileSearch,
  Info,
  Languages,
  Play,
} from "lucide-react";
import ErrorMessage from "../components/ErrorMessage.jsx";
import ModelStatusCard from "../components/ModelStatusCard.jsx";
import PageHeader from "../components/PageHeader.jsx";
import SectionCard from "../components/SectionCard.jsx";
import StatusBadge from "../components/StatusBadge.jsx";
import TextDetectionPanel from "../components/TextDetectionPanel.jsx";
import {
  formatFileSize,
  getScans,
  runTextDetection,
  submitText,
} from "../services/api.js";

const MAX_TEXT_CHARS = 100000;

function countWords(value) {
  const trimmed = value.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).filter(Boolean).length;
}

export default function TextAnalysisPage() {
  const [text, setText] = useState("");
  const [lastSubmittedText, setLastSubmittedText] = useState(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [submissionResult, setSubmissionResult] = useState(null);
  const [detectionResult, setDetectionResult] = useState(null);

  const [existingScans, setExistingScans] = useState([]);
  const [selectedExistingScanId, setSelectedExistingScanId] = useState("");
  const [selectedExistingScanType, setSelectedExistingScanType] = useState("document");

  useEffect(() => {
    let active = true;
    getScans({ limit: 20 })
      .then((res) => {
        if (!active) return;
        const candidates = (res.scans || []).filter((s) =>
          ["document", "image", "text"].includes(s.input_type)
        );
        setExistingScans(candidates);
      })
      .catch(() => {
        if (active) setExistingScans([]);
      });
    return () => {
      active = false;
    };
  }, [submissionResult]);

  const stats = useMemo(() => {
    return {
      characters: text.length,
      words: countWords(text),
    };
  }, [text]);

  const handleRunDirectDetection = async (event) => {
    event.preventDefault();
    if (isSubmitting) return;

    setError(null);

    if (!text.trim()) {
      setError(
        "Please enter or paste Bangla, English, or Mixed-language text before running detection."
      );
      return;
    }

    if (text.length > MAX_TEXT_CHARS) {
      setError(
        `Text exceeds the maximum allowed length of ${MAX_TEXT_CHARS.toLocaleString()} characters.`
      );
      return;
    }

    setIsSubmitting(true);
    setSelectedExistingScanId("");
    try {
      let activeSubmission = submissionResult;
      if (!activeSubmission || lastSubmittedText !== text) {
        activeSubmission = await submitText(text);
        setSubmissionResult(activeSubmission);
        setLastSubmittedText(text);
      }

      const det = await runTextDetection(activeSubmission.scan_id, {
        textSource: "stored_text",
      });
      setDetectionResult(det);
    } catch (err) {
      setError(err.message || "Failed to analyze submitted text.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handlePickExistingScan = (scanId) => {
    setSelectedExistingScanId(scanId);
    setError(null);
    if (!scanId) return;
    const found = existingScans.find((item) => item.scan_id === scanId);
    setSelectedExistingScanType(found?.input_type || "document");
  };

  const activePanelScanId =
    selectedExistingScanId || submissionResult?.scan_id || null;
  const activePanelInputType = selectedExistingScanId
    ? selectedExistingScanType
    : "text";

  return (
    <div className="space-y-6">
      <PageHeader
        title="Bangla & English AI Text Detection"
        description="Analyze pasted Bangla, English, mixed-language text, or stored OCR and document extractions using NLP stylometry, ML classification, and Explainable AI."
        badge={
          <StatusBadge
            status="connected"
            label="AI Text Detection Active · Phase 7"
          />
        }
      />

      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-tm-purple/35 bg-tm-purple/10 px-3 py-1 text-xs font-medium text-tm-purple-light">
          <Languages aria-hidden="true" className="h-3.5 w-3.5" />
          Bangla Support (বাংলা · U+0980–U+09FF)
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-tm-purple/35 bg-tm-purple/10 px-3 py-1 text-xs font-medium text-tm-purple-light">
          <Languages aria-hidden="true" className="h-3.5 w-3.5" />
          English Support
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-tm-purple/35 bg-tm-purple/10 px-3 py-1 text-xs font-medium text-tm-purple-light">
          <AlignLeft aria-hidden="true" className="h-3.5 w-3.5" />
          Mixed Bangla-English Support
        </span>
      </div>

      {error && <ErrorMessage title="Text analysis error" message={error} />}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <SectionCard
          title="Direct Text Input"
          subtitle="Paste Bangla, English, or mixed-language text (preserved verbatim, never rewritten)"
          className="lg:col-span-2"
          action={
            <button
              type="button"
              onClick={() => {
                setText("");
                setError(null);
              }}
              disabled={text.length === 0 || isSubmitting}
              className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-3 py-1.5 text-xs font-medium text-tm-text transition hover:border-tm-purple/40 disabled:cursor-not-allowed disabled:opacity-45 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
            >
              <Eraser aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Clear</span>
            </button>
          }
        >
          <form onSubmit={handleRunDirectDetection} className="space-y-4">
            <label htmlFor="tm-text-analysis-input" className="sr-only">
              Text to inspect
            </label>
            <textarea
              id="tm-text-analysis-input"
              rows={11}
              value={text}
              disabled={isSubmitting}
              onChange={(event) => setText(event.target.value)}
              placeholder="Paste English, বাংলা, or mixed Bangla-English text here for AI text pattern analysis..."
              className="w-full rounded-xl border border-tm-border bg-tm-bg p-4 text-sm leading-relaxed text-tm-text placeholder:text-tm-muted/60 focus:border-tm-purple focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple/40 disabled:opacity-60"
            />

            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 text-xs text-tm-muted">
              <div className="flex flex-wrap items-center gap-4 tabular-nums">
                <span>
                  Words:{" "}
                  <strong className="font-semibold text-tm-text">
                    {stats.words}
                  </strong>
                </span>
                <span>
                  Characters:{" "}
                  <strong
                    className={`font-semibold ${
                      stats.characters > MAX_TEXT_CHARS
                        ? "text-rose-300"
                        : "text-tm-text"
                    }`}
                  >
                    {stats.characters.toLocaleString()}
                  </strong>{" "}
                  / {MAX_TEXT_CHARS.toLocaleString()}
                </span>
                <span>
                  Minimum:{" "}
                  <strong className="text-tm-text">25 words</strong> · Full
                  context:{" "}
                  <strong className="text-tm-text">100+ words</strong>
                </span>
              </div>

              <button
                type="submit"
                disabled={isSubmitting || text.trim().length === 0}
                className="inline-flex items-center justify-center gap-2 rounded-lg bg-tm-purple px-4 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light"
              >
                {isSubmitting ? (
                  <>
                    <progress
                      aria-label="Running AI text detection"
                      className="loading-spinner"
                    />
                    <span>Running Detection...</span>
                  </>
                ) : (
                  <>
                    <Play aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>Run Detection</span>
                  </>
                )}
              </button>
            </div>
          </form>

          {/* Existing OCR / Document Scan Selector */}
          {existingScans.length > 0 && (
            <div className="mt-4 border-t border-tm-border pt-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2.5 text-xs">
              <div className="flex items-center gap-2 text-tm-muted">
                <FileSearch
                  aria-hidden="true"
                  className="h-4 w-4 shrink-0 text-tm-purple-light"
                />
                <span>
                  Or inspect an existing OCR / PDF / DOCX / Text scan:
                </span>
              </div>

              <select
                aria-label="Select existing scan for AI text detection"
                value={selectedExistingScanId}
                onChange={(e) => handlePickExistingScan(e.target.value)}
                className="rounded-lg border border-tm-border bg-tm-sidebar px-3 py-1.5 text-xs text-tm-text focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
              >
                <option value="">— Direct Pasted Text Mode —</option>
                {existingScans.map((sc) => (
                  <option key={sc.scan_id} value={sc.scan_id}>
                    [{sc.input_type.toUpperCase()}]{" "}
                    {sc.original_filename || "pasted_text.txt"} ·{" "}
                    {sc.scan_id.slice(0, 8)}
                    {sc.ocr_status === "completed" ? " (OCR Ready)" : ""}
                  </option>
                ))}
              </select>
            </div>
          )}
        </SectionCard>

        <div className="space-y-4">
          <ModelStatusCard compact={false} />

          <SectionCard
            title="Interpretive Safeguards"
            subtitle="Evidence-based academic & forensic reporting"
          >
            <div className="rounded-lg border border-tm-border bg-tm-bg/70 p-3">
              <div className="flex items-start gap-2">
                <Info
                  aria-hidden="true"
                  className="mt-0.5 h-4 w-4 shrink-0 text-tm-purple-light"
                />
                <p className="text-xs leading-relaxed text-tm-muted">
                  Text-only analysis cannot reliably determine whether a human
                  edited an AI-generated text, nor does formal style or grammar
                  correctness prove AI authorship.
                </p>
              </div>
            </div>
          </SectionCard>
        </div>
      </div>

      {submissionResult && !selectedExistingScanId && (
        <SectionCard
          title="Intake & Integrity Record"
          subtitle="Persisted in MongoDB trustmatrix.scans and trustmatrix.scan_files"
          action={
            <Link
              to={`/history/${encodeURIComponent(submissionResult.scan_id)}`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-3 py-1.5 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25"
            >
              <span>Open Scan Record</span>
              <ArrowRight aria-hidden="true" className="h-3.5 w-3.5" />
            </Link>
          }
        >
          <div className="mb-3 flex items-center gap-2 text-xs text-emerald-300">
            <CheckCircle2 aria-hidden="true" className="h-4 w-4 shrink-0" />
            <span>
              Original UTF-8 passage stored and verified via SHA-256 without
              modifying user text.
            </span>
          </div>

          <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <dt className="text-tm-muted">Scan ID</dt>
              <dd className="mt-1 font-mono text-tm-purple-light break-all">
                {submissionResult.scan_id}
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <dt className="text-tm-muted">Intake Status</dt>
              <dd className="mt-1.5">
                <StatusBadge status={submissionResult.status} />
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <dt className="text-tm-muted">Words / Characters</dt>
              <dd className="mt-1 font-medium text-tm-text">
                {submissionResult.word_count.toLocaleString()} words ·{" "}
                {submissionResult.character_count.toLocaleString()} chars
              </dd>
            </div>
            <div className="rounded-lg border border-tm-border bg-tm-bg/60 p-3">
              <dt className="text-tm-muted">UTF-8 Size</dt>
              <dd className="mt-1 font-medium text-tm-text">
                {formatFileSize(submissionResult.size_bytes)}
              </dd>
            </div>
          </dl>
        </SectionCard>
      )}

      {activePanelScanId && (
        <TextDetectionPanel
          key={`text-det-${activePanelScanId}`}
          scanId={activePanelScanId}
          inputType={activePanelInputType}
          initialResult={
            selectedExistingScanId
              ? null
              : detectionResult?.scan_id === activePanelScanId
              ? detectionResult
              : null
          }
          showModelCard={false}
        />
      )}
    </div>
  );
}
