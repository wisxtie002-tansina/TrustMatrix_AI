import { useCallback, useEffect, useRef, useState } from "react";
import {
  Camera,
  CheckCircle2,
  RefreshCcw,
  UploadCloud,
  VideoOff,
  XCircle,
} from "lucide-react";
import ErrorMessage from "./ErrorMessage.jsx";
import { formatFileSize, uploadFile } from "../services/api.js";

function mapCameraError(err) {
  if (!err) return "Unable to start camera preview.";
  if (err.name === "NotAllowedError" || err.name === "PermissionDeniedError") {
    return "Camera permission was denied. Allow camera access in your browser address bar, or switch to File Upload.";
  }
  if (err.name === "NotFoundError" || err.name === "DevicesNotFoundError") {
    return "No camera hardware was detected on this device. Use File Upload instead.";
  }
  if (err.name === "NotReadableError" || err.name === "TrackStartError") {
    return "Camera is currently in use by another application.";
  }
  return err.message || "Camera access is unavailable in this browser context.";
}

export default function CameraCapture({
  onUploadSuccess,
  onSwitchToUpload,
  captureLabel = "document_capture",
}) {
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const abortControllerRef = useRef(null);

  const [cameraState, setCameraState] = useState("idle"); // idle | requesting | live | captured | unavailable
  const [capturedBlob, setCapturedBlob] = useState(null);
  const [capturedUrl, setCapturedUrl] = useState(null);
  const [cameraError, setCameraError] = useState(null);
  const [isUploading, setIsUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [statusNotice, setStatusNotice] = useState(null);

  const stopCameraTracks = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      stopCameraTracks();
      if (abortControllerRef.current) {
        abortControllerRef.current.abort();
      }
    };
  }, [stopCameraTracks]);

  useEffect(() => {
    if (!capturedBlob) {
      setCapturedUrl(null);
      return undefined;
    }
    const url = URL.createObjectURL(capturedBlob);
    setCapturedUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [capturedBlob]);

  const startCamera = useCallback(async () => {
    setCameraError(null);
    setStatusNotice(null);
    setCapturedBlob(null);

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getUserMedia !== "function"
    ) {
      setCameraState("unavailable");
      setCameraError(
        "Browser camera API (navigator.mediaDevices.getUserMedia) is unavailable in this context. Please use File Upload."
      );
      return;
    }

    setCameraState("requesting");
    stopCameraTracks();

    try {
      const mediaStream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: "environment" },
          width: { ideal: 1920 },
          height: { ideal: 1080 },
        },
        audio: false,
      });

      streamRef.current = mediaStream;
      setCameraState("live");

      requestAnimationFrame(() => {
        if (videoRef.current) {
          videoRef.current.srcObject = mediaStream;
        }
      });
    } catch (err) {
      stopCameraTracks();
      setCameraState("unavailable");
      setCameraError(mapCameraError(err));
    }
  }, [stopCameraTracks]);

  const handleCaptureFrame = () => {
    const video = videoRef.current;
    if (!video || video.videoWidth === 0 || video.videoHeight === 0) {
      setCameraError("Camera stream is still initializing. Try capturing again.");
      return;
    }

    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      setCameraError("Browser canvas context is unavailable.");
      return;
    }

    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
    canvas.toBlob(
      (blob) => {
        if (!blob) {
          setCameraError("Failed to encode captured frame.");
          return;
        }
        stopCameraTracks();
        setCapturedBlob(blob);
        setCameraState("captured");
      },
      "image/jpeg",
      0.92
    );
  };

  const handleConfirmUpload = async () => {
    if (!capturedBlob || isUploading) return;

    setIsUploading(true);
    setCameraError(null);
    setStatusNotice(null);
    setProgress(0);

    const timestamp = new Date().toISOString().replace(/[:.]/g, "-");
    const captureFile = new File(
      [capturedBlob],
      `${captureLabel}_${timestamp}.jpg`,
      { type: "image/jpeg" }
    );

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const response = await uploadFile(captureFile, {
        source: "camera",
        onProgress: (pct) => setProgress(pct),
        signal: controller.signal,
      });
      setStatusNotice("Camera capture uploaded and preprocessed successfully.");
      if (typeof onUploadSuccess === "function") {
        onUploadSuccess(response);
      }
    } catch (err) {
      if (err.isCanceled) {
        setStatusNotice("Camera upload canceled.");
      } else {
        setCameraError(err.message || "Failed to upload captured image.");
      }
      setProgress(0);
    } finally {
      setIsUploading(false);
      abortControllerRef.current = null;
    }
  };

  return (
    <div className="space-y-4">
      {cameraState === "idle" && (
        <div className="rounded-xl border border-dashed border-tm-border bg-tm-bg/70 px-6 py-9 text-center">
          <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-lg border border-tm-border bg-tm-elevated text-tm-purple-light">
            <Camera aria-hidden="true" className="h-5 w-5" />
          </div>
          <h3 className="mt-3 text-sm font-semibold text-tm-text">
            Capture with Browser Camera
          </h3>
          <p className="mt-1.5 mx-auto max-w-md text-xs leading-relaxed text-tm-muted">
            Grant temporary camera access to capture a physical document or
            image. Camera tracks stop automatically right after capture or when
            leaving this page.
          </p>
          <div className="mt-4 flex flex-wrap items-center justify-center gap-2.5">
            <button
              type="button"
              onClick={startCamera}
              className="inline-flex items-center gap-2 rounded-lg bg-tm-purple px-4 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90 focus:outline-none focus-visible:ring-2 focus-visible:ring-tm-purple-light"
            >
              <Camera aria-hidden="true" className="h-3.5 w-3.5" />
              <span>Enable Camera</span>
            </button>
            {onSwitchToUpload && (
              <button
                type="button"
                onClick={onSwitchToUpload}
                className="inline-flex items-center gap-2 rounded-lg border border-tm-border bg-tm-elevated px-4 py-2 text-xs font-medium text-tm-text transition hover:border-tm-purple/40"
              >
                <UploadCloud aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Use File Upload Fallback</span>
              </button>
            )}
          </div>
        </div>
      )}

      {cameraState === "requesting" && (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-col items-center justify-center rounded-xl border border-tm-border bg-tm-bg/70 px-6 py-10 text-center"
        >
          <progress
            aria-label="Requesting browser camera permission"
            className="loading-spinner"
          />
          <p className="mt-3 text-xs text-tm-muted">
            Waiting for browser camera permission...
          </p>
        </div>
      )}

      {cameraState === "live" && (
        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-4 space-y-4">
          <div className="overflow-hidden rounded-lg border border-tm-border bg-black">
            <video
              ref={videoRef}
              autoPlay
              playsInline
              muted
              className="mx-auto max-h-80 w-full object-contain"
            />
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs text-tm-muted">
              Align document edges clearly inside the camera frame.
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  stopCameraTracks();
                  setCameraState("idle");
                }}
                className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-3 py-1.5 text-xs font-medium text-tm-muted transition hover:text-tm-text"
              >
                <VideoOff aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Stop Camera</span>
              </button>
              <button
                type="button"
                onClick={handleCaptureFrame}
                className="inline-flex items-center gap-1.5 rounded-lg bg-tm-purple px-4 py-1.5 text-xs font-medium text-white transition hover:bg-tm-purple/90"
              >
                <Camera aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Capture Image</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {cameraState === "captured" && capturedUrl && (
        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-4 space-y-4">
          <div className="rounded-lg border border-tm-border bg-tm-sidebar p-3">
            <div className="mb-2 flex items-center justify-between text-xs text-tm-muted">
              <span>Captured Frame Preview</span>
              <span>{formatFileSize(capturedBlob?.size)}</span>
            </div>
            <img
              src={capturedUrl}
              alt="Captured frame from camera"
              className="mx-auto max-h-80 w-auto rounded-md object-contain"
            />
          </div>

          {isUploading && (
            <div className="space-y-1.5" role="status" aria-live="polite">
              <div className="flex items-center justify-between text-xs text-tm-muted">
                <span>Uploading camera capture &amp; running OpenCV preprocessing...</span>
                <span className="font-mono text-tm-text">{progress}%</span>
              </div>
              <progress
                aria-label="Camera upload progress"
                className="tm-progress-bar"
                max={100}
                value={progress}
              />
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2">
            {!isUploading ? (
              <>
                <button
                  type="button"
                  onClick={startCamera}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-tm-border bg-tm-elevated px-3.5 py-1.5 text-xs font-medium text-tm-text transition hover:border-tm-purple/40"
                >
                  <RefreshCcw aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Retake</span>
                </button>
                <button
                  type="button"
                  onClick={handleConfirmUpload}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-tm-purple px-4 py-1.5 text-xs font-medium text-white transition hover:bg-tm-purple/90"
                >
                  <UploadCloud aria-hidden="true" className="h-3.5 w-3.5" />
                  <span>Confirm &amp; Upload</span>
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => abortControllerRef.current?.abort()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200"
              >
                <XCircle aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Cancel</span>
              </button>
            )}
          </div>
        </div>
      )}

      {cameraState === "unavailable" && (
        <div className="rounded-xl border border-tm-border bg-tm-bg/70 p-5 space-y-3">
          <ErrorMessage
            title="Camera unavailable"
            message={cameraError}
            onRetry={startCamera}
          />
          {onSwitchToUpload && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={onSwitchToUpload}
                className="inline-flex items-center gap-1.5 rounded-lg bg-tm-purple px-3.5 py-2 text-xs font-medium text-white transition hover:bg-tm-purple/90"
              >
                <UploadCloud aria-hidden="true" className="h-3.5 w-3.5" />
                <span>Switch to File Upload Fallback</span>
              </button>
            </div>
          )}
        </div>
      )}

      {cameraError && cameraState !== "unavailable" && (
        <ErrorMessage title="Camera notice" message={cameraError} />
      )}

      {statusNotice && (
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
    </div>
  );
}
