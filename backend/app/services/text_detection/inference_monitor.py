"""Thread-safe inference latency/availability telemetry and log-privacy safeguards (Phase 7.2).

Strict privacy invariant:
- Never records, caches, or logs raw user text, segment text, filenames, or credentials.
"""

from collections import deque
from datetime import datetime, timezone
import logging
import math
import re
import threading
from typing import Any

_MONGO_URI_RE = re.compile(r"mongodb(?:\+srv)?://[^\s\"'<>]+", re.IGNORECASE)
_JSON_TEXT_FIELD_RE = re.compile(
    r'("(?:raw_text|original_text|normalized_text|text)"\s*:\s*)"(?:\\.|[^"\\])*"',
    re.DOTALL,
)
MAX_LOG_MESSAGE_CHARS = 600


def redact_sensitive_text(message: str) -> str:
    """Redact connection URIs, JSON text payloads, and oversized multiline strings from log messages."""
    if not message:
        return message
    cleaned = _MONGO_URI_RE.sub("mongodb://[REDACTED_URI]", message)
    cleaned = _JSON_TEXT_FIELD_RE.sub(r'\1"[REDACTED_USER_TEXT]"', cleaned)
    if "\n" in cleaned:
        cleaned = cleaned.replace("\r", " ").replace("\n", " ")
    if len(cleaned) > MAX_LOG_MESSAGE_CHARS:
        cleaned = cleaned[:MAX_LOG_MESSAGE_CHARS] + "...[TRUNCATED_FOR_LOG_PRIVACY]"
    return cleaned


class SensitiveContentLogFilter(logging.Filter):
    """Logging filter preventing raw user text and MongoDB credentials from appearing in logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)
        redacted = redact_sensitive_text(rendered)
        if redacted != rendered:
            record.msg = redacted
            record.args = ()
        return True


def install_privacy_log_filter(logger_names: tuple[str, ...] = ("app", "uvicorn.error")) -> None:
    """Attach `SensitiveContentLogFilter` idempotently to application loggers."""
    for name in logger_names:
        target = logging.getLogger(name)
        if not any(isinstance(flt, SensitiveContentLogFilter) for flt in target.filters):
            target.addFilter(SensitiveContentLogFilter())


def sanitize_validation_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove raw user text inputs from FastAPI/Pydantic 422 validation error payloads."""
    sanitized: list[dict[str, Any]] = []
    for item in errors:
        entry = dict(item)
        loc = tuple(str(part).lower() for part in entry.get("loc", ()))
        raw_input = entry.get("input")
        if "text" in loc or (isinstance(raw_input, str) and len(raw_input) > 48):
            entry["input"] = "[REDACTED_TEXT_INPUT]"
        elif isinstance(raw_input, dict) and any(
            k in raw_input for k in ("text", "raw_text", "original_text")
        ):
            safe_dict = dict(raw_input)
            for k in ("text", "raw_text", "original_text"):
                if k in safe_dict:
                    safe_dict[k] = "[REDACTED_TEXT_INPUT]"
            entry["input"] = safe_dict
        sanitized.append(entry)
    return sanitized


class InferenceTelemetryMonitor:
    """In-memory thread-safe counter and bounded latency tracker for Phase 7.2 monitoring."""

    def __init__(self, max_samples: int = 200) -> None:
        self._lock = threading.Lock()
        self._max_samples = max(10, int(max_samples))
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._total_requests = 0
            self._evaluated_predictions = 0
            self._model_unavailable_count = 0
            self._evaluation_incomplete_blocked = 0
            self._insufficient_text_count = 0
            self._rejected_input_count = 0
            self._integrity_failure_count = 0
            self._requests_by_language: dict[str, int] = {
                "english": 0,
                "bangla": 0,
                "mixed": 0,
            }
            self._model_latencies_ms: deque[float] = deque(maxlen=self._max_samples)
            self._pipeline_latencies_ms: deque[float] = deque(maxlen=self._max_samples)
            self._last_prediction_at: str | None = None
            self._last_model_version: str | None = None
            self._last_dataset_version: str | None = None

    def record_rejected_input(self) -> None:
        with self._lock:
            self._total_requests += 1
            self._rejected_input_count += 1

    def record_analysis_outcome(
        self,
        *,
        language: str,
        outcome_kind: str,
        pipeline_latency_ms: float,
        model_inference_latency_ms: float | None = None,
        model_version: str | None = None,
        dataset_version: str | None = None,
    ) -> None:
        """Record safe numeric telemetry for a completed analysis invocation."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._total_requests += 1
            if language in self._requests_by_language:
                self._requests_by_language[language] += 1

            if math.isfinite(pipeline_latency_ms) and pipeline_latency_ms >= 0:
                self._pipeline_latencies_ms.append(round(float(pipeline_latency_ms), 3))

            if outcome_kind == "evaluated_prediction":
                self._evaluated_predictions += 1
                self._last_prediction_at = now_iso
                self._last_model_version = model_version
                self._last_dataset_version = dataset_version
                if (
                    model_inference_latency_ms is not None
                    and math.isfinite(model_inference_latency_ms)
                    and model_inference_latency_ms >= 0
                ):
                    self._model_latencies_ms.append(round(float(model_inference_latency_ms), 3))
            elif outcome_kind == "insufficient_text":
                self._insufficient_text_count += 1
            elif outcome_kind == "evaluation_incomplete_blocked":
                self._evaluation_incomplete_blocked += 1
            elif outcome_kind == "integrity_failure":
                self._integrity_failure_count += 1
                self._model_unavailable_count += 1
            else:
                self._model_unavailable_count += 1

    @staticmethod
    def _summarize_latencies(samples: list[float]) -> dict[str, float | int | None]:
        if not samples:
            return {
                "sample_count": 0,
                "last_ms": None,
                "avg_ms": None,
                "p95_ms": None,
                "max_ms": None,
            }
        ordered = sorted(samples)
        p95_idx = min(len(ordered) - 1, max(0, math.ceil(0.95 * len(ordered)) - 1))
        return {
            "sample_count": len(samples),
            "last_ms": round(samples[-1], 2),
            "avg_ms": round(sum(samples) / len(samples), 2),
            "p95_ms": round(ordered[p95_idx], 2),
            "max_ms": round(ordered[-1], 2),
        }

    def snapshot(self) -> dict[str, Any]:
        """Return an immutable snapshot of live inference telemetry."""
        with self._lock:
            model_samples = list(self._model_latencies_ms)
            pipe_samples = list(self._pipeline_latencies_ms)
            return {
                "total_requests": self._total_requests,
                "evaluated_predictions": self._evaluated_predictions,
                "model_unavailable_count": self._model_unavailable_count,
                "evaluation_incomplete_blocked": self._evaluation_incomplete_blocked,
                "insufficient_text_count": self._insufficient_text_count,
                "rejected_input_count": self._rejected_input_count,
                "integrity_failure_count": self._integrity_failure_count,
                "requests_by_language": dict(self._requests_by_language),
                "model_inference_latency_ms": self._summarize_latencies(model_samples),
                "pipeline_latency_ms": self._summarize_latencies(pipe_samples),
                "last_prediction_at": self._last_prediction_at,
                "last_model_version": self._last_model_version,
                "last_dataset_version": self._last_dataset_version,
            }


INFERENCE_MONITOR = InferenceTelemetryMonitor()
