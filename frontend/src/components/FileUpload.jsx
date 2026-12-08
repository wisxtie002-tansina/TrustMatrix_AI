import { useEffect, useId, useRef, useState } from "react";
import {
  CheckCircle2,
  FileText,
  Trash2,
  UploadCloud,
  XCircle,
} from "lucide-react";
import ErrorMessage from "./ErrorMessage.jsx";
import { formatFileSize, uploadFile } from "../services/api.js";

function extractExtension(filename = "") {
  const idx = filename.lastIndexOf(".");
  return idx >= 0 ? filename.slice(idx).toLowerCase() : "";
}

export default function FileUpload({
  allowedExtensions = [".pdf", ".docx", ".jpg", ".jpeg", ".png"],
  accept = ".pdf,.docx,.jpg,.jpeg,.png",
  maxSizeMb = 20,
  helperLabel = "PDF, DOCX, JPG, JPEG, or PNG",
  onUploadSuccess,
}) {
  const inputId = useId();
  const fileInputRef = useRef(null);
  const abortControllerRef = useRef(null);

  const [selectedFile, setSelectedFile] = useState(null);
  const [previewUrl, setPreviewUrl] = useState(null);
  const [previewKind, setPreviewKind] = useState(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState(null);
  const [statusNotice, setStatusNotice] = useState(null);

  useEffect(() => {
    if (!selectedFile) {
      setPreviewUrl(null);
      setPreviewKind(null);
      return undefined;
    }

    const ext = extractExtension(selectedFile.name);
    if ([".jpg", ".jpeg", ".png"].includes(ext)) {
      const objectUrl = URL.createObjectURL(selectedFile);
      setPreviewUrl(objectUrl);
      setPreviewKind("image");
      return () => URL.revokeObjectURL(objectUrl);
    }

    if (ext === ".pdf") {
      const objectUrl = URL.createObjectURL(selectedFile);
      setPreviewUrl(objectUrl);
      setPreviewKind("pdf");
      return () => URL.revokeObjectURL(objectUrl);
    }

    setPreviewUrl(null);
    setPreviewKind("document");
    return undefined;
  }, [selectedFile]);

  useEffect(() => {
    return () => {
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, []);

  const validateCandidateFile = (file) => {
    if (!file) return "Please select a file to upload.";
    const ext = extractExtension(file.name);

    if (ext === ".doc") {
      return "Legacy .doc format is not supported unless converted safely. Please save the document as .docx or .pdf and upload again.";
    }

    if (!allowedExtensions.includes(ext)) {
      return `Unsupported file type "${ext || "unknown"}". Allowed formats: ${helperLabel}.`;
    }

    if (file.size === 0) {
      return "The selected file is empty (0 bytes).";
    }

    const maxBytes = maxSizeMb * 1024 * 1024;
    if (file.size > maxBytes) {
      return `File exceeds the maximum upload size of ${maxSizeMb} MB (${formatFileSize(file.size)} selected).`;
    }

    return null;
  };

  const handleSelectFile = (file) => {
    setError(null);
    setStatusNotice(null);
    setProgress(0);

    const validationMessage = validateCandidateFile(file);
    if (validationMessage) {
      setSelectedFile(null);
      setError(validationMessage);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
      return;
    }

    setSelectedFile(file);
  };

  const handleInputChange = (event) => {
    const file = event.target.files?.[0];
    if (file) {
      handleSelectFile(file);
    }
  };

  const handleDrop = (event) => {
    event.preventDefault();
    setIsDragging(false);
    if (isUploading) return;

    const file = event.dataTransfer.files?.[0];
    if (file) {
      handleSelectFile(file);
    }
  };

  const handleClearSelection = () => {
    if (isUploading) return;
    setSelectedFile(null);
    setError(null);
    setStatusNotice(null);
    setProgress(0);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleCancelUpload = () => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
    }
  };

  const handleUpload = async () => {
    if (!selectedFile || isUploading) return;

    setIsUploading(true);
    setError(null);
    setStatusNotice(null);
    setProgress(0);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const response = await uploadFile(selectedFile, {
        source: "upload",
        onProgress: (pct) => setProgress(pct),
        signal: controller.signal,
      });
      setStatusNotice(`Uploaded "${response.original_filename}" successfully.`);
      if (typeof onUploadSuccess === "function") {
        onUploadSuccess(response);
      }
    } catch (err) {
      if (err.isCanceled) {
        setStatusNotice("Upload canceled.");
      } else {
        setError(err.message || "File upload failed.");
      }
      setProgress(0);
    } finally {
      setIsUploading(false);
      abortControllerRef.current = null;
    }
  };

  return (
    <div className="space-y-4">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          if (!isUploading) setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        className={`rounded-xl border-2 border-dashed p-6 text-center transition ${
          isDragging
            ? "border-tm-purple bg-tm-purple/10"
            : "border-tm-border bg-tm-bg/70 hover:border-tm-purple/45"
        }`}
      >
        <input
          id={inputId}
          ref={fileInputRef}
          type="file"
          accept={accept}
          disabled={isUploading}
          onChange={handleInputChange}
          className="sr-only"
        />

        <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-lg border border-tm-border bg-tm-elevated text-tm-purple-light">
          <UploadCloud aria-hidden="true" className="h-5 w-5" />
        </div>

        <p className="mt-3 text-sm font-semibold text-tm-text">
          Drag and drop your file here
        </p>
        <p className="mt-1 text-xs text-tm-muted">
          Supported formats: <strong className="text-tm-text">{helperLabel}</strong>{" "}
          · Max size: <strong className="text-tm-text">{maxSizeMb} MB</strong>
        </p>

        <div className="mt-4">
          <label
            htmlFor={inputId}
            className={`inline-flex cursor-pointer items-center gap-2 rounded-lg border border-tm-purple/40 bg-tm-purple/15 px-4 py-2 text-xs font-medium text-tm-purple-light transition hover:bg-tm-purple/25 ${
              isUploading ? "pointer-events-none opacity-50" : ""
            }`}
          >
            <span>Browse Files</span>
          </label>
        </div>
      </div>

      {error && <ErrorMessage title="Upload validation error" message={error} />}

      {statusNotice && !error && (
        <div
          role="status"
          aria-live="polite"
          className="flex items-center gap-2 rounded-xl border border-emerald-500/35 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-200"
        >
          <CheckCircle2
            aria-hidden="true"
            className="h-4 w-4 shrink-0 text-emerald-300"
          />
          <span>{statusNotice}</span>
        </div>
      )}

      {selectedFile && (
        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-4 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div className="flex items-center gap-3 min-w-0">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-tm-border bg-tm-elevated text-tm-purple-light">
                <FileText aria-hidden="true" className="h-4 w-4" />
              </div>
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-tm-text">
                  {selectedFile.name}
                </p>
                <p className="text-xs text-tm-muted">
                  {formatFileSize(selectedFile.size)} ·{" "}
                  {selectedFile.type || "Binary signature verified on upload"}
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2 shrink-0">
              {!isUploading ? (
                <>
                  <button
                    type="button"
                    onClick={handleClearSelection}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-3 py-1.5 text-xs font-medium text-tm-muted transition hover:text-tm-text"
                  >
                    <Trash2 aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>Remove</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleUpload}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-tm-purple px-4 py-1.5 text-xs font-medium text-white transition hover:bg-tm-purple/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light"
                  >
                    <UploadCloud aria-hidden="true" className="h-3.5 w-3.5" />
                    <span>Upload &amp; Queue Scan</span>
                  </button>
                </>
              ) : (
                <button
                  type="button"
                  onClick={handleCancelUpload}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 transition hover:bg-rose-500/25"
                >
                  <XCircle aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Cancel Upload</span>
                </button>
              )}
            </div>
          </div>

          {isUploading && (
            <div className="space-y-1.5" role="status" aria-live="polite">
              <div className="flex items-center justify-between text-xs text-tm-muted">
                <span>Uploading and verifying file signature...</span>
                <span className="font-mono text-tm-text">{progress}%</span>
              </div>
              <progress
                aria-label="File upload progress"
                className="tm-progress-bar"
                max={100}
                value={progress}
              />
            </div>
          )}

          {previewKind === "image" && previewUrl && (
            <div className="rounded-lg border border-tm-border bg-tm-sidebar p-3">
              <p className="mb-2 text-xs font-medium text-tm-muted">
                Local Image Preview
              </p>
              <img
                src={previewUrl}
                alt={`Selected preview of ${selectedFile.name}`}
                className="max-h-64 w-auto mx-auto rounded-md object-contain"
              />
            </div>
          )}

          {previewKind === "pdf" && previewUrl && (
            <div className="rounded-lg border border-tm-border bg-tm-sidebar p-3">
              <p className="mb-2 text-xs font-medium text-tm-muted">
                Local PDF Preview
              </p>
              <iframe
                src={previewUrl}
                title={`Preview of ${selectedFile.name}`}
                className="h-72 w-full rounded-md border border-tm-border bg-tm-bg"
              />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
