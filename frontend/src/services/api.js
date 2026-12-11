/**
 * Reusable Fetch and XMLHttpRequest API client for TrustMatrix AI.
 * Centralizes backend base URL configuration, error handling, and upload progress.
 */

const RAW_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";
export const API_BASE_URL = RAW_BASE_URL.replace(/\/+$/, "");

const DEFAULT_TIMEOUT_MS = 8000;
const UPLOAD_TIMEOUT_MS = 60000;

/**
 * Format a byte count into a readable KB or MB string.
 */
export function formatFileSize(bytes) {
  if (bytes === null || bytes === undefined || Number.isNaN(Number(bytes))) {
    return "—";
  }
  const value = Number(bytes);
  if (value < 1024) {
    return `${value} B`;
  }
  if (value < 1024 * 1024) {
    return `${(value / 1024).toFixed(1)} KB`;
  }
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
}

/**
 * Perform an HTTP request against the FastAPI backend.
 * Handles timeouts, network errors, HTTP errors, invalid JSON, and empty responses.
 */
export async function apiRequest(path, options = {}) {
  const {
    method = "GET",
    body,
    headers = {},
    timeoutMs = DEFAULT_TIMEOUT_MS,
  } = options;

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  const requestHeaders = {
    Accept: "application/json",
    ...headers,
  };

  if (body !== undefined && !(body instanceof FormData)) {
    requestHeaders["Content-Type"] = "application/json";
  }

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers: requestHeaders,
      body:
        body === undefined || body instanceof FormData
          ? body
          : JSON.stringify(body),
      signal: controller.signal,
    });

    if (response.status === 204) {
      return null;
    }

    const rawText = await response.text();
    const contentType = response.headers.get("content-type") || "";
    const expectsJson = contentType.includes("application/json");

    let data = null;
    if (rawText.trim().length > 0) {
      if (expectsJson) {
        try {
          data = JSON.parse(rawText);
        } catch {
          const parseError = new Error(
            "Received malformed JSON from the backend server."
          );
          parseError.status = response.status;
          throw parseError;
        }
      } else {
        data = rawText;
      }
    }

    if (!response.ok) {
      let detailMessage =
        data && typeof data === "object" && typeof data.detail === "string"
          ? data.detail
          : `Request failed with HTTP status ${response.status}.`;
      if (
        data &&
        typeof data === "object" &&
        Array.isArray(data.errors) &&
        data.errors.length > 0 &&
        typeof data.errors[0]?.msg === "string"
      ) {
        detailMessage = `${detailMessage} (${data.errors[0].msg})`;
      }
      const error = new Error(detailMessage);
      error.status = response.status;
      error.data = data;
      throw error;
    }

    return data;
  } catch (error) {
    if (error.name === "AbortError") {
      const timeoutError = new Error(
        "Backend request timed out. Verify FastAPI is running on port 8000."
      );
      timeoutError.isNetworkError = true;
      throw timeoutError;
    }
    if (error.status === undefined) {
      error.isNetworkError = true;
    }
    throw error;
  } finally {
    clearTimeout(timeoutId);
  }
}

/**
 * Fetch live backend & MongoDB health status.
 */
export async function getHealth() {
  try {
    const data = await apiRequest("/api/v1/health");
    return {
      reachable: true,
      httpStatus: 200,
      data,
      error: null,
    };
  } catch (error) {
    if (error.status === 503 && error.data && typeof error.data === "object") {
      return {
        reachable: true,
        httpStatus: 503,
        data: error.data,
        error: "Backend is running, but MongoDB is disconnected.",
      };
    }

    return {
      reachable: false,
      httpStatus: error.status ?? null,
      data: null,
      error:
        error.message ||
        "Unable to reach the FastAPI backend at " + API_BASE_URL,
    };
  }
}

/**
 * Fetch paginated scan records from GET /api/v1/scans.
 */
export async function getScans(params = {}) {
  const query = new URLSearchParams();
  if (params.skip !== undefined) query.set("skip", String(params.skip));
  if (params.limit !== undefined) query.set("limit", String(params.limit));
  if (params.status) query.set("status", params.status);
  if (params.inputType) query.set("input_type", params.inputType);
  const qs = query.toString();

  const data = await apiRequest(`/api/v1/scans${qs ? `?${qs}` : ""}`);
  if (!data || !Array.isArray(data.scans)) {
    return { scans: [], total: 0, skip: 0, limit: params.limit || 20 };
  }
  return data;
}

/**
 * Fetch an individual scan record from GET /api/v1/scans/{scan_id}.
 */
export async function getScanById(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}`);
}

/**
 * Fetch safe file metadata associated with a scan from GET /api/v1/scans/{scan_id}/files.
 */
export async function getScanFiles(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  const data = await apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/files`
  );
  return Array.isArray(data) ? data : [];
}

/**
 * Build a safe preview URL for original or processed image variants.
 */
export function getScanPreviewUrl(scanId, variant = "original") {
  return `${API_BASE_URL}/api/v1/scans/${encodeURIComponent(
    scanId
  )}/preview/${encodeURIComponent(variant)}`;
}

/**
 * Fetch real MongoDB-backed dashboard summary from GET /api/v1/dashboard/summary.
 */
export async function getDashboardSummary() {
  const data = await apiRequest("/api/v1/dashboard/summary");
  if (!data || typeof data !== "object") {
    throw new Error("Received an empty dashboard summary response.");
  }
  return data;
}

/**
 * Upload a file via XMLHttpRequest to POST /api/v1/scans/upload with real byte progress
 * and optional cancellation support.
 */
export function uploadFile(file, options = {}) {
  const {
    source = "upload",
    onProgress,
    signal,
    timeoutMs = UPLOAD_TIMEOUT_MS,
  } = options;

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const formData = new FormData();
    formData.append("file", file);
    formData.append("source", source);

    xhr.open("POST", `${API_BASE_URL}/api/v1/scans/upload`, true);
    xhr.timeout = timeoutMs;
    xhr.setRequestHeader("Accept", "application/json");

    const handleAbortSignal = () => {
      xhr.abort();
    };

    if (signal) {
      if (signal.aborted) {
        const abortErr = new Error("Upload canceled.");
        abortErr.isCanceled = true;
        reject(abortErr);
        return;
      }
      signal.addEventListener("abort", handleAbortSignal, { once: true });
    }

    const cleanupSignal = () => {
      if (signal) {
        signal.removeEventListener("abort", handleAbortSignal);
      }
    };

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && typeof onProgress === "function") {
        const percent = Math.round((event.loaded / event.total) * 100);
        onProgress(percent);
      }
    };

    xhr.onload = () => {
      cleanupSignal();
      let parsed = null;
      if (xhr.responseText && xhr.responseText.trim().length > 0) {
        try {
          parsed = JSON.parse(xhr.responseText);
        } catch {
          const jsonErr = new Error(
            "Received an invalid JSON response from the upload server."
          );
          jsonErr.status = xhr.status;
          reject(jsonErr);
          return;
        }
      }

      if (xhr.status >= 200 && xhr.status < 300) {
        if (typeof onProgress === "function") {
          onProgress(100);
        }
        resolve(parsed);
        return;
      }

      const detail =
        parsed && typeof parsed === "object" && typeof parsed.detail === "string"
          ? parsed.detail
          : `Upload failed with HTTP status ${xhr.status}.`;
      const httpErr = new Error(detail);
      httpErr.status = xhr.status;
      httpErr.data = parsed;
      reject(httpErr);
    };

    xhr.onerror = () => {
      cleanupSignal();
      const netErr = new Error(
        "Network error while uploading file. Ensure the FastAPI backend is running on port 8000."
      );
      netErr.isNetworkError = true;
      reject(netErr);
    };

    xhr.ontimeout = () => {
      cleanupSignal();
      const timeErr = new Error("File upload timed out.");
      timeErr.isNetworkError = true;
      reject(timeErr);
    };

    xhr.onabort = () => {
      cleanupSignal();
      const cancelErr = new Error("Upload canceled by user.");
      cancelErr.isCanceled = true;
      reject(cancelErr);
    };

    xhr.send(formData);
  });
}

/**
 * Submit pasted Bangla, English, or mixed-language text to POST /api/v1/scans/text.
 */
export async function submitText(text) {
  return apiRequest("/api/v1/scans/text", {
    method: "POST",
    body: { text },
    timeoutMs: 15000,
  });
}

/**
 * Fetch Tesseract, language model, and handwriting adapter diagnostics from GET /api/v1/ocr/health.
 */
export async function getOcrHealth() {
  return apiRequest("/api/v1/ocr/health");
}

/**
 * Trigger OCR or native text extraction for a stored scan via POST /api/v1/scans/{scan_id}/ocr.
 */
export async function runScanOcr(scanId, options = {}) {
  if (!scanId) {
    throw new Error("A valid scan ID is required to run OCR.");
  }
  const {
    language = "auto",
    forceOcr = false,
    includeHandwriting = false,
  } = options;

  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/ocr`, {
    method: "POST",
    body: {
      language,
      force_ocr: forceOcr,
      include_handwriting: includeHandwriting,
    },
    timeoutMs: 90000,
  });
}

/**
 * Fetch stored page-wise OCR results for a scan from GET /api/v1/scans/{scan_id}/ocr.
 */
export async function getScanOcrResults(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/ocr`);
}

/**
 * Fetch Phase 6 PDF & DOCX forensic capability and dependency diagnostics from GET /api/v1/forensics/health.
 */
export async function getForensicsHealth() {
  return apiRequest("/api/v1/forensics/health");
}

/**
 * Trigger a new read-only PDF or DOCX forensic analysis run via POST /api/v1/scans/{scan_id}/forensics.
 */
export async function runDocumentForensics(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required to run document forensics.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/forensics`, {
    method: "POST",
    timeoutMs: 90000,
  });
}

/**
 * Retrieve the latest stored forensic run and historical run list via GET /api/v1/scans/{scan_id}/forensics.
 */
export async function getDocumentForensics(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/forensics`);
}

/**
 * Retrieve a specific historical forensic run via GET /api/v1/scans/{scan_id}/forensics/{run_id}.
 */
export async function getDocumentForensicsByRun(scanId, runId) {
  if (!scanId || !runId) {
    throw new Error("Valid scan ID and forensic run ID are required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/forensics/${encodeURIComponent(
      runId
    )}`
  );
}

/**
 * Fetch Phase 7 Bangla & English AI Text Detection engine and model diagnostics from GET /api/v1/text-detection/health.
 */
export async function getTextDetectionHealth() {
  return apiRequest("/api/v1/text-detection/health");
}

/**
 * Execute Phase 7 AI Text Detection on a stored scan via POST /api/v1/scans/{scan_id}/text-detection.
 */
export async function runTextDetection(scanId, options = {}) {
  if (!scanId) {
    throw new Error("A valid scan ID is required to run AI text detection.");
  }
  const { textSource = "auto", ocrPageNumbers = null } = options;
  const payload = { text_source: textSource };
  if (Array.isArray(ocrPageNumbers) && ocrPageNumbers.length > 0) {
    payload.ocr_page_numbers = ocrPageNumbers;
  }

  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/text-detection`,
    {
      method: "POST",
      body: payload,
      timeoutMs: 60000,
    }
  );
}

/**
 * Fetch the latest Phase 7 AI Text Detection run and run history via GET /api/v1/scans/{scan_id}/text-detection.
 */
export async function getTextDetection(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/text-detection`
  );
}

/**
 * Fetch a specific historical Phase 7 AI Text Detection run via GET /api/v1/scans/{scan_id}/text-detection/{detection_run_id}.
 */
export async function getTextDetectionByRun(scanId, detectionRunId) {
  if (!scanId || !detectionRunId) {
    throw new Error("Valid scan ID and detection run ID are required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(
      scanId
    )}/text-detection/${encodeURIComponent(detectionRunId)}`
  );
}

/**
 * Fetch Phase 8 Image Forensics engine capability and model-adapter status from GET /api/v1/image-forensics/health.
 */
export async function getImageForensicsHealth() {
  return apiRequest("/api/v1/image-forensics/health");
}

/**
 * Execute Phase 8 Image Forensics analysis on a stored image scan via POST /api/v1/scans/{scan_id}/image-forensics.
 */
export async function runImageForensics(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required to run image forensics.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/image-forensics`,
    {
      method: "POST",
      timeoutMs: 90000,
    }
  );
}

/**
 * Retrieve the latest Phase 8 Image Forensics run and run history via GET /api/v1/scans/{scan_id}/image-forensics.
 */
export async function getImageForensics(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/image-forensics`
  );
}

/**
 * Retrieve a specific historical Phase 8 Image Forensics run via GET /api/v1/scans/{scan_id}/image-forensics/{run_id}.
 */
export async function getImageForensicsByRun(scanId, runId) {
  if (!scanId || !runId) {
    throw new Error("Valid scan ID and image forensic run ID are required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(
      scanId
    )}/image-forensics/${encodeURIComponent(runId)}`
  );
}

/**
 * Build a safe URL to stream a generated Phase 8 forensic PNG visualization artifact.
 */
export function getImageForensicArtifactUrl(scanId, artifactName, runId = null) {
  const base = `${API_BASE_URL}/api/v1/scans/${encodeURIComponent(
    scanId
  )}/image-forensics/artifacts/${encodeURIComponent(artifactName)}`;
  return runId ? `${base}?run_id=${encodeURIComponent(runId)}` : base;
}

/**
 * Fetch Phase 9 knowledge-base capabilities and corpus size from GET /api/v1/knowledge/health.
 */
export async function getKnowledgeHealth() {
  return apiRequest("/api/v1/knowledge/health");
}

/**
 * Run a bilingual (Bangla/English) lexical BM25 knowledge search via POST /api/v1/knowledge/search.
 */
export async function searchKnowledge({ query, topK = 5, language = null } = {}) {
  const trimmed = (query || "").trim();
  if (!trimmed) {
    throw new Error("Enter a Bangla or English search query.");
  }
  const body = { query: trimmed, top_k: topK };
  if (language) {
    body.language = language;
  }
  return apiRequest("/api/v1/knowledge/search", {
    method: "POST",
    body,
    timeoutMs: 20000,
  });
}

/**
 * Phase 10: latest stored unified intelligence report (or null), report history and module readiness.
 */
export async function getIntelligenceReport(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/intelligence-report`
  );
}

/**
 * Phase 10: generate (or reuse an identical) unified intelligence report from stored Phase 6–9 results.
 */
export async function generateIntelligenceReport(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required to generate an intelligence report.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/intelligence-report`,
    { method: "POST", timeoutMs: 60000 }
  );
}

/**
 * Phase 10: retrieve one historical intelligence report by report ID.
 */
export async function getIntelligenceReportById(scanId, reportId) {
  if (!scanId || !reportId) {
    throw new Error("Valid scan ID and report ID are required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/intelligence-reports/${encodeURIComponent(
      reportId
    )}`
  );
}

/**
 * Phase 11: latest risk assessment (or null), assessment history and whether it reflects the latest report.
 */
export async function getRiskAssessment(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/risk-assessment`);
}

/**
 * Phase 11: generate (or reuse an identical) deterministic risk assessment from the current intelligence report.
 */
export async function generateRiskAssessment(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required to generate a risk assessment.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/risk-assessment`, {
    method: "POST",
    timeoutMs: 60000,
  });
}

/**
 * Phase 11: retrieve one historical risk assessment.
 */
export async function getRiskAssessmentById(scanId, assessmentId) {
  if (!scanId || !assessmentId) {
    throw new Error("Valid scan ID and assessment ID are required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/risk-assessments/${encodeURIComponent(
      assessmentId
    )}`
  );
}

/**
 * Phase 12: supported barcode formats, decoder version and catalog status.
 */
export async function getBarcodeCapabilities() {
  return apiRequest("/api/v1/barcode/capabilities");
}

/**
 * Phase 12: decode, validate and look up barcodes in an uploaded image scan (reuses an identical stored result).
 */
export async function runBarcodeAnalysis(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required to analyze barcodes.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/barcode-analysis`, {
    method: "POST",
    timeoutMs: 60000,
  });
}

/**
 * Phase 12: latest barcode analysis for a scan (or null) and the scan's analysis history.
 */
export async function getBarcodeAnalysis(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/barcode-analysis`);
}

/**
 * Phase 12: one historical barcode analysis.
 */
export async function getBarcodeAnalysisById(scanId, analysisId) {
  if (!scanId || !analysisId) {
    throw new Error("Valid scan ID and analysis ID are required.");
  }
  return apiRequest(
    `/api/v1/scans/${encodeURIComponent(scanId)}/barcode-analyses/${encodeURIComponent(analysisId)}`
  );
}

/**
 * Phase 12: most recent barcode analyses across scans.
 */
export async function getRecentBarcodeAnalyses(limit = 10) {
  const safeLimit = Math.min(Math.max(Number(limit) || 10, 1), 50);
  return apiRequest(`/api/v1/barcode-analyses?limit=${safeLimit}`);
}

/**
 * Phase 13: supported QR formats, payload types, scoring methodology and safety notices.
 */
export async function getQrCapabilities() {
  return apiRequest("/api/v1/qr/capabilities");
}

/**
 * Phase 13: decode QR codes in an uploaded image scan and assess them offline (reuses an identical stored result).
 * Decoded links are never fetched or resolved by the server.
 */
export async function runQrAnalysis(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required to analyze QR codes.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/qr-analysis`, {
    method: "POST",
    timeoutMs: 60000,
  });
}

/**
 * Phase 13: latest QR analysis for a scan (or null) and the scan's analysis history.
 */
export async function getQrAnalysis(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/qr-analysis`);
}

/**
 * Phase 13: one historical QR analysis.
 */
export async function getQrAnalysisById(scanId, analysisId) {
  if (!scanId || !analysisId) {
    throw new Error("Valid scan ID and analysis ID are required.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/qr-analyses/${encodeURIComponent(analysisId)}`);
}

/**
 * Phase 13: most recent QR analyses across scans.
 */
export async function getRecentQrAnalyses(limit = 10) {
  const safeLimit = Math.min(Math.max(Number(limit) || 10, 1), 50);
  return apiRequest(`/api/v1/qr-analyses?limit=${safeLimit}`);
}

/**
 * Phase 14: unified dashboard statistics (stored results only; risk levels from Phase 11 assessments).
 */
export async function getDashboardOverview(recentLimit = 8) {
  const safeLimit = Math.min(Math.max(Number(recentLimit) || 8, 1), 25);
  return apiRequest(`/api/v1/dashboard/overview?recent_limit=${safeLimit}`);
}

/**
 * Phase 14: read-only unified overview of every analysis module for one scan.
 */
export async function getScanOverview(scanId) {
  if (!scanId) {
    throw new Error("A valid scan ID is required.");
  }
  return apiRequest(`/api/v1/scans/${encodeURIComponent(scanId)}/overview`);
}
