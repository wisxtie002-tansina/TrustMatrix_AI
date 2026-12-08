import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  FileSearch,
  Play,
} from "lucide-react";
import EmptyState from "./EmptyState.jsx";
import ErrorMessage from "./ErrorMessage.jsx";
import LoadingState from "./LoadingState.jsx";
import OCRConfidenceBadge from "./OCRConfidenceBadge.jsx";
import OCRLanguageSelector from "./OCRLanguageSelector.jsx";
import OCRPageSelector from "./OCRPageSelector.jsx";
import OCRStatusCard from "./OCRStatusCard.jsx";
import SectionCard from "./SectionCard.jsx";
import { getScanOcrResults, runScanOcr } from "../services/api.js";

function legacyClipboardFallback(text) {
  const prevFocus = document.activeElement;
  const field = document.createElement("textarea");
  field.value = text;
  field.setAttribute("readonly", "");
  field.style.cssText = "position:fixed;inset-block-start:0;opacity:0";
  document.body.appendChild(field);
  field.select();
  try {
    return document.execCommand("copy");
  } finally {
    field.remove();
    prevFocus?.focus?.({ preventScroll: true });
  }
}

export default function OCRViewer({
  scanId,
  filename = "document",
  showForceOcr = true,
  initialSummary = null,
}) {
  const [summary, setSummary] = useState(initialSummary);
  const [language, setLanguage] = useState("auto");
  const [forceOcr, setForceOcr] = useState(false);
  const [includeHandwriting, setIncludeHandwriting] = useState(false);
  const [activePageIndex, setActivePageIndex] = useState(0);
  const [showBoxes, setShowBoxes] = useState(false);

  const [isLoadingStored, setIsLoadingStored] = useState(!initialSummary);
  const [isRunning, setIsRunning] = useState(false);
  const [error, setError] = useState(null);

  const [copiedTarget, setCopiedTarget] = useState(null); // 'page' | 'all' | null
  const [liveCopyAnnouncement, setLiveCopyAnnouncement] = useState("");
  const lastAnnouncementRef = useRef("");
  const copyTimerRef = useRef(null);

  const loadExistingOcr = useCallback(async () => {
    if (!scanId) return;
    setIsLoadingStored(true);
    setError(null);
    try {
      const data = await getScanOcrResults(scanId);
      setSummary(data);
      setActivePageIndex(0);
    } catch (err) {
      setError(err.message || "Unable to fetch stored OCR status.");
    } finally {
      setIsLoadingStored(false);
    }
  }, [scanId]);

  useEffect(() => {
    if (!initialSummary) {
      loadExistingOcr();
    } else {
      setSummary(initialSummary);
      setActivePageIndex(0);
      setIsLoadingStored(false);
    }
  }, [scanId, initialSummary, loadExistingOcr]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleRunOcr = async () => {
    if (!scanId || isRunning) return;
    setIsRunning(true);
    setError(null);

    try {
      const data = await runScanOcr(scanId, {
        language,
        forceOcr,
        includeHandwriting,
      });
      setSummary(data);
      setActivePageIndex(0);
    } catch (err) {
      setError(err.message || "OCR processing failed.");
      loadExistingOcr();
    } finally {
      setIsRunning(false);
    }
  };

  const announceCopy = (message, targetKey) => {
    if (copyTimerRef.current) {
      clearTimeout(copyTimerRef.current);
    }
    let nextMessage = message;
    if (nextMessage === lastAnnouncementRef.current) {
      nextMessage += "\u00A0";
    }
    lastAnnouncementRef.current = nextMessage;
    setCopiedTarget(targetKey);
    setLiveCopyAnnouncement(nextMessage);

    copyTimerRef.current = setTimeout(() => {
      setCopiedTarget(null);
      setLiveCopyAnnouncement("");
    }, 2000);
  };

  const handleCopyText = async (textToCopy, targetKey) => {
    if (!textToCopy) return;
    try {
      await navigator.clipboard.writeText(textToCopy);
      announceCopy("Copied to clipboard", targetKey);
    } catch {
      const ok = legacyClipboardFallback(textToCopy);
      announceCopy(ok ? "Copied to clipboard" : "Copy failed", ok ? targetKey : null);
    }
  };

  const handleDownloadTxt = () => {
    const content = summary?.combined_text || "";
    if (!content) return;
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    const baseName = filename.replace(/\.[^.]+$/, "") || "scan";
    link.href = url;
    link.download = `${baseName}_ocr_extracted.txt`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };

  const pages = summary?.pages || [];
  const hasPages = pages.length > 0;
  const activePage = pages[activePageIndex] || pages[0] || null;

  return (
    <SectionCard
      title="Bangla & English OCR / Text Extraction"
      subtitle="Explicitly trigger printed-text OCR (Tesseract ben+eng) or native PDF/DOCX text extraction"
    >
      <div className="space-y-4">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3 rounded-xl border border-tm-border bg-tm-bg/70 p-3.5">
          <div className="flex flex-wrap items-center gap-3">
            <OCRLanguageSelector
              language={language}
              onChangeLanguage={setLanguage}
              forceOcr={forceOcr}
              onChangeForceOcr={setForceOcr}
              showForceOcr={showForceOcr}
              disabled={isRunning}
            />

            <label className="inline-flex items-center gap-1.5 text-xs text-tm-muted cursor-pointer select-none">
              <input
                type="checkbox"
                checked={includeHandwriting}
                disabled={isRunning}
                onChange={(event) =>
                  setIncludeHandwriting(event.target.checked)
                }
                className="h-3.5 w-3.5 rounded border-tm-border accent-tm-purple"
              />
              <span>Experimental Handwriting Adapter</span>
            </label>
          </div>

          <button
            type="button"
            onClick={handleRunOcr}
            disabled={isRunning || !scanId}
            className="inline-flex items-center justify-center gap-2 rounded-lg bg-tm-purple px-4 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90 disabled:cursor-not-allowed disabled:opacity-55 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light shrink-0"
          >
            {isRunning ? (
              <>
                <progress
                  aria-label="Running OCR extraction"
                  className="loading-spinner"
                />
                <span>Running OCR...</span>
              </>
            ) : (
              <>
                <Play aria-hidden="true" className="h-3.5 w-3.5" />
                <span>{hasPages ? "Re-run OCR" : "Run OCR"}</span>
              </>
            )}
          </button>
        </div>

        {(error || summary?.ocr_error) && (
          <ErrorMessage
            title="OCR processing error"
            message={error || summary?.ocr_error}
            onRetry={handleRunOcr}
          />
        )}

        {isLoadingStored ? (
          <LoadingState message="Checking stored OCR results..." />
        ) : isRunning ? (
          <LoadingState message="Extracting Bangla & English text and word bounding boxes..." />
        ) : !hasPages ? (
          <EmptyState
            icon={FileSearch}
            title="OCR Not Yet Executed"
            description="Select Auto / Mixed (ben+eng), Bangla, or English above and click Run OCR to extract text and word bounding boxes."
          />
        ) : (
          <div className="space-y-4">
            <OCRStatusCard summary={summary} />

            <OCRPageSelector
              pages={pages}
              activePageIndex={activePageIndex}
              onSelectPage={setActivePageIndex}
            />

            {activePage && (
              <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-4 space-y-3">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 border-b border-tm-border pb-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className="font-semibold text-tm-text">
                      Page / Unit {activePage.page_number}
                    </span>
                    <span className="text-tm-muted">·</span>
                    <span className="font-mono text-tm-muted">
                      {activePage.extraction_method} ({activePage.engine}{" "}
                      {activePage.engine_version})
                    </span>
                    <OCRConfidenceBadge
                      meanConfidence={activePage.mean_word_confidence}
                      extractionMethod={activePage.extraction_method}
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      role="status"
                      aria-live="polite"
                      className={`text-xs font-medium text-emerald-300 transition-opacity ${
                        liveCopyAnnouncement ? "opacity-100" : "opacity-0"
                      }`}
                    >
                      {liveCopyAnnouncement}
                    </span>

                    <button
                      type="button"
                      onClick={() =>
                        handleCopyText(activePage.extracted_text, "page")
                      }
                      className="inline-flex min-h-7 items-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-2.5 py-1 text-xs font-medium text-tm-text transition hover:border-tm-purple/45"
                    >
                      {copiedTarget === "page" ? (
                        <Check
                          aria-hidden="true"
                          className="h-3.5 w-3.5 text-emerald-300"
                        />
                      ) : (
                        <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                      )}
                      <span>Copy Page Text</span>
                    </button>

                    {pages.length > 1 && (
                      <button
                        type="button"
                        onClick={() =>
                          handleCopyText(summary.combined_text, "all")
                        }
                        className="inline-flex min-h-7 items-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-2.5 py-1 text-xs font-medium text-tm-text transition hover:border-tm-purple/45"
                      >
                        {copiedTarget === "all" ? (
                          <Check
                            aria-hidden="true"
                            className="h-3.5 w-3.5 text-emerald-300"
                          />
                        ) : (
                          <Copy aria-hidden="true" className="h-3.5 w-3.5" />
                        )}
                        <span>Copy All Pages</span>
                      </button>
                    )}

                    <button
                      type="button"
                      onClick={handleDownloadTxt}
                      disabled={!summary.combined_text}
                      className="inline-flex min-h-7 items-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-2.5 py-1 text-xs font-medium text-tm-text transition hover:border-tm-purple/45 disabled:opacity-45"
                    >
                      <Download aria-hidden="true" className="h-3.5 w-3.5" />
                      <span>Download TXT</span>
                    </button>
                  </div>
                </div>

                {activePage.warnings && activePage.warnings.length > 0 && (
                  <div className="space-y-1.5">
                    {activePage.warnings.map((warning, idx) => (
                      <div
                        key={idx}
                        className="flex items-start gap-2 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs text-amber-200"
                      >
                        <AlertTriangle
                          aria-hidden="true"
                          className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-300"
                        />
                        <span>{warning}</span>
                      </div>
                    ))}
                  </div>
                )}

                {activePage.extracted_text ? (
                  <pre
                    tabIndex={0}
                    className="max-h-96 overflow-auto rounded-lg border border-tm-border bg-tm-sidebar p-4 font-sans text-sm leading-relaxed whitespace-pre-wrap break-words text-tm-text"
                  >
                    {activePage.extracted_text}
                  </pre>
                ) : (
                  <div className="rounded-lg border border-dashed border-tm-border bg-tm-sidebar px-4 py-8 text-center text-xs text-tm-muted">
                    No extractable text was found on this page.
                  </div>
                )}

                {activePage.blocks && activePage.blocks.length > 0 && (
                  <div className="pt-1">
                    <button
                      type="button"
                      onClick={() => setShowBoxes((prev) => !prev)}
                      className="text-xs font-medium text-tm-purple-light hover:text-tm-text underline underline-offset-2"
                    >
                      {showBoxes
                        ? `Hide Word Bounding Boxes (${activePage.blocks.length})`
                        : `Inspect Word Bounding Boxes (${activePage.blocks.length} tokens)`}
                    </button>

                    {showBoxes && (
                      <div className="mt-2.5 max-h-60 overflow-auto rounded-lg border border-tm-border bg-tm-sidebar">
                        <table className="w-full text-left text-xs">
                          <thead className="sticky top-0 bg-tm-card text-tm-muted border-b border-tm-border">
                            <tr>
                              <th className="px-3 py-2 font-medium">Word</th>
                              <th className="px-3 py-2 font-medium">
                                Block / Line
                              </th>
                              <th className="px-3 py-2 font-medium">
                                Bounding Box (x, y, w, h)
                              </th>
                              <th className="px-3 py-2 font-medium">
                                Raw Score
                              </th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-tm-border/60">
                            {activePage.blocks.slice(0, 200).map((blk, idx) => (
                              <tr key={idx}>
                                <td className="px-3 py-1.5 font-medium text-tm-text">
                                  {blk.text}
                                </td>
                                <td className="px-3 py-1.5 font-mono text-tm-muted">
                                  B{blk.block_num}:L{blk.line_num}
                                </td>
                                <td className="px-3 py-1.5 font-mono text-tm-muted">
                                  ({blk.bbox.x}, {blk.bbox.y}, {blk.bbox.width},{" "}
                                  {blk.bbox.height})
                                </td>
                                <td className="px-3 py-1.5 font-mono text-tm-text">
                                  {blk.confidence !== null &&
                                  blk.confidence !== undefined
                                    ? blk.confidence.toFixed(1)
                                    : "—"}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </SectionCard>
  );
}
