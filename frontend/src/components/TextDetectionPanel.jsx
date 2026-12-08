import { useCallback, useEffect, useState } from "react";
import { BrainCircuit, FileText, Play } from "lucide-react";
import DetectionHistory from "./DetectionHistory.jsx";
import EmptyState from "./EmptyState.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import ExplanationPanel from "./ExplanationPanel.jsx";
import LanguageDistribution from "./LanguageDistribution.jsx";
import LinguisticFeatures from "./LinguisticFeatures.jsx";
import LoadingState from "./LoadingState.jsx";
import ModelStatusCard from "./ModelStatusCard.jsx";
import SectionCard from "./SectionCard.jsx";
import SegmentAnalysis from "./SegmentAnalysis.jsx";
import TextDetectionResult from "./TextDetectionResult.jsx";
import {
  getScanOcrResults,
  getTextDetection,
  getTextDetectionByRun,
  runTextDetection,
} from "../services/api.js";

const DETECTION_TABS = [
  { id: "overview", label: "Explanations & Findings" },
  { id: "segments", label: "Sentence & Paragraph Segments" },
  { id: "features", label: "Linguistic & Stylometric Metrics" },
  { id: "history", label: "Detection History" },
];

export default function TextDetectionPanel({
  scanId,
  inputType = "text",
  initialResult = null,
  showModelCard = true,
}) {
  const [result, setResult] = useState(initialResult);
  const [activeTab, setActiveTab] = useState("overview");
  const [textSource, setTextSource] = useState("auto");
  const [ocrPages, setOcrPages] = useState([]);
  const [selectedOcrPages, setSelectedOcrPages] = useState([]);

  const [isLoadingStored, setIsLoadingStored] = useState(!initialResult);
  const [isRunning, setIsRunning] = useState(false);
  const [isSwitchingRun, setIsSwitchingRun] = useState(false);
  const [error, setError] = useState(null);

  const loadStoredState = useCallback(async () => {
    if (!scanId) return;
    setIsLoadingStored(true);
    setError(null);
    try {
      const detData = await getTextDetection(scanId);
      setResult(detData);

      if (inputType === "document" || inputType === "image") {
        try {
          const ocrSummary = await getScanOcrResults(scanId);
          const pagesWithText = (ocrSummary?.pages || []).filter(
            (p) => p.extracted_text && p.extracted_text.trim().length > 0
          );
          setOcrPages(pagesWithText);
        } catch {
          setOcrPages([]);
        }
      }
    } catch (err) {
      setError(err.message || "Unable to fetch stored AI text detection results.");
    } finally {
      setIsLoadingStored(false);
    }
  }, [scanId, inputType]);

  useEffect(() => {
    if (initialResult) {
      setResult(initialResult);
      setIsLoadingStored(false);
    } else {
      loadStoredState();
    }
  }, [scanId, initialResult, loadStoredState]);

  const handleToggleOcrPage = (pageNum) => {
    setSelectedOcrPages((prev) =>
      prev.includes(pageNum)
        ? prev.filter((n) => n !== pageNum)
        : [...prev, pageNum].sort((a, b) => a - b)
    );
  };

  const handleRunDetection = async () => {
    if (!scanId || isRunning) return;
    setIsRunning(true);
    setError(null);
    try {
      const effectiveSource =
        inputType === "text" ? "stored_text" : textSource;
      const pagesToPass =
        (effectiveSource === "ocr_results" || effectiveSource === "auto") &&
        selectedOcrPages.length > 0
          ? selectedOcrPages
          : null;

      const data = await runTextDetection(scanId, {
        textSource: effectiveSource,
        ocrPageNumbers: pagesToPass,
      });
      setResult(data);
      setActiveTab("overview");
    } catch (err) {
      setError(err.message || "AI text detection failed.");
    } finally {
      setIsRunning(false);
    }
  };

  const handleSelectRun = async (detectionRunId) => {
    if (!scanId || !detectionRunId || detectionRunId === result?.detection_run_id) {
      return;
    }
    setIsSwitchingRun(true);
    setError(null);
    try {
      const data = await getTextDetectionByRun(scanId, detectionRunId);
      setResult(data);
    } catch (err) {
      setError(err.message || "Unable to load selected historical detection run.");
    } finally {
      setIsSwitchingRun(false);
    }
  };

  const hasRun = Boolean(result?.detection_run_id);
  const supportsSourcePicker =
    inputType === "document" || inputType === "image";

  return (
    <SectionCard
      title="Bangla & English AI Text Detection Engine (Phase 7)"
      subtitle="NLP stylometry, repetition analysis, lightweight ML classification, segment inspection, and Explainable AI"
    >
      <div className="space-y-4">
        {showModelCard && <ModelStatusCard compact={true} />}

        {/* Execution Toolbar & Existing OCR Result Selector */}
        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-3.5 space-y-3">
          <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3 text-xs">
              <span className="inline-flex items-center gap-1.5 text-tm-muted">
                <FileText
                  aria-hidden="true"
                  className="h-4 w-4 text-tm-purple-light"
                />
                <span>
                  Original submitted text is preserved verbatim and never
                  rewritten
                </span>
              </span>

              {supportsSourcePicker && (
                <label className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-sidebar px-2.5 py-1 text-xs text-tm-muted">
                  <span>Text Source:</span>
                  <select
                    value={textSource}
                    disabled={isRunning}
                    onChange={(e) => setTextSource(e.target.value)}
                    className="bg-transparent text-xs text-tm-text focus:outline-none"
                  >
                    <option value="auto" className="bg-tm-card">
                      Auto (Stored OCR or Native PDF/DOCX)
                    </option>
                    <option value="ocr_results" className="bg-tm-card">
                      Stored OCR Output ({ocrPages.length} page(s))
                    </option>
                    {inputType === "document" && (
                      <option value="native_document" className="bg-tm-card">
                        Native PDF / DOCX Text Stream
                      </option>
                    )}
                  </select>
                </label>
              )}
            </div>

            <button
              type="button"
              onClick={handleRunDetection}
              disabled={isRunning || !scanId}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-tm-purple px-4 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90 disabled:cursor-not-allowed disabled:opacity-55 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light shrink-0"
            >
              {isRunning ? (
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
                  <span>{hasRun ? "Re-run Detection" : "Run Detection"}</span>
                </>
              )}
            </button>
          </div>

          {/* Existing OCR Page Selection when OCR pages exist */}
          {supportsSourcePicker &&
            ocrPages.length > 0 &&
            (textSource === "auto" || textSource === "ocr_results") && (
              <div className="border-t border-tm-border pt-2.5 flex flex-wrap items-center gap-2 text-xs">
                <span className="text-tm-muted">
                  OCR Page Selection (leave unchecked for all pages):
                </span>
                {ocrPages.map((pg) => {
                  const checked = selectedOcrPages.includes(pg.page_number);
                  return (
                    <label
                      key={pg.page_number}
                      className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 cursor-pointer select-none transition ${
                        checked
                          ? "border-tm-purple/50 bg-tm-purple/15 text-tm-purple-light"
                          : "border-tm-border bg-tm-sidebar text-tm-muted hover:text-tm-text"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={isRunning}
                        onChange={() => handleToggleOcrPage(pg.page_number)}
                        className="h-3 w-3 rounded border-tm-border accent-tm-purple"
                      />
                      <span>
                        Page {pg.page_number} ({pg.word_count}w)
                      </span>
                    </label>
                  );
                })}
              </div>
            )}
        </div>

        {(error || result?.detection_error) && (
          <ErrorMessage
            title="AI text detection error"
            message={error || result?.detection_error}
            onRetry={handleRunDetection}
          />
        )}

        {isLoadingStored ? (
          <LoadingState message="Checking stored AI text detection runs..." />
        ) : isRunning ? (
          <LoadingState message="Extracting Bangla/English NLP features, evaluating segments, and generating explanations..." />
        ) : isSwitchingRun ? (
          <LoadingState message="Loading selected historical detection run from MongoDB..." />
        ) : !hasRun ? (
          <EmptyState
            icon={BrainCircuit}
            title="AI Text Detection Not Yet Executed"
            description="Click Run Detection above to analyze Bangla, English, or Mixed-language text for sentence pacing, vocabulary diversity, repetition patterns, segment indicators, and ML feature contributions."
          />
        ) : (
          <div className="space-y-4">
            <TextDetectionResult result={result} />

            <LanguageDistribution
              language={result.language}
              distribution={result.language_distribution}
              overview={result.linguistic_features?.overview}
            />

            {/* Single-row scrollable accessible tab bar (underline + color indicator per WCAG 1.4.1) */}
            <div
              role="tablist"
              aria-label="AI text detection analysis sections"
              className="flex overflow-x-auto border-b border-tm-border"
            >
              {DETECTION_TABS.map((tab) => {
                const selected = activeTab === tab.id;
                const label =
                  tab.id === "history" && result.previous_runs?.length
                    ? `${tab.label} (${result.previous_runs.length})`
                    : tab.label;

                return (
                  <button
                    key={tab.id}
                    id={`text-det-tab-${tab.id}`}
                    role="tab"
                    type="button"
                    aria-selected={selected}
                    onClick={(e) => {
                      setActiveTab(tab.id);
                      e.currentTarget.scrollIntoView({
                        block: "nearest",
                        inline: "nearest",
                      });
                    }}
                    className="forensic-tab relative flex-none px-3.5 py-2.5 text-xs font-medium text-tm-muted transition hover:text-tm-text focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple"
                  >
                    {label}
                  </button>
                );
              })}
            </div>

            <div
              role="tabpanel"
              aria-labelledby={`text-det-tab-${activeTab}`}
              tabIndex={0}
              className="focus:outline-none"
            >
              {activeTab === "overview" && (
                <ExplanationPanel explanations={result.explanations || []} />
              )}
              {activeTab === "segments" && (
                <SegmentAnalysis
                  segments={result.segment_results || []}
                  summary={result.segment_summary}
                />
              )}
              {activeTab === "features" && (
                <LinguisticFeatures features={result.linguistic_features} />
              )}
              {activeTab === "history" && (
                <DetectionHistory
                  runs={result.previous_runs || []}
                  activeRunId={result.detection_run_id}
                  onSelectRun={handleSelectRun}
                  isSwitching={isSwitchingRun}
                />
              )}
            </div>
          </div>
        )}
      </div>
    </SectionCard>
  );
}
