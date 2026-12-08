import { useCallback, useEffect, useState } from "react";
import { AlertCircle, BrainCircuit, CheckCircle2, Info, RefreshCw } from "lucide-react";
import StatusBadge from "./StatusBadge.jsx";
import { getTextDetectionHealth } from "../services/api.js";

const EVAL_STATUS_META = {
  trained_and_evaluated: {
    badgeStatus: "connected",
    label: "Trained & Evaluated",
    tone: "border-emerald-500/35 bg-emerald-500/10 text-emerald-200",
  },
  loaded_evaluation_incomplete: {
    badgeStatus: "queued",
    label: "Loaded · Eval Incomplete",
    tone: "border-amber-500/35 bg-amber-500/10 text-amber-200",
  },
  model_unavailable: {
    badgeStatus: "planned",
    label: "Untrained · Model Unavailable",
    tone: "border-tm-border bg-tm-bg/70 text-tm-muted",
  },
};

const LANGUAGE_LABELS = {
  bangla: "Bangla (বাংলা)",
  english: "English",
  mixed: "Mixed (Bangla + English)",
};

export default function ModelStatusCard({ compact = false, externalHealth = null }) {
  const [health, setHealth] = useState(externalHealth);
  const [isLoading, setIsLoading] = useState(!externalHealth);
  const [error, setError] = useState(null);

  const fetchHealth = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await getTextDetectionHealth();
      setHealth(data);
    } catch (err) {
      setError(err.message || "Unable to load AI text detection model diagnostics.");
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    if (externalHealth) {
      setHealth(externalHealth);
      setIsLoading(false);
    } else {
      fetchHealth();
    }
  }, [externalHealth, fetchHealth]);

  const evalMeta =
    health && health.integrity_healthy === false
      ? {
          badgeStatus: "disconnected",
          label: "Integrity Check Failed",
          tone: "border-rose-500/40 bg-rose-500/10 text-rose-200",
        }
      : EVAL_STATUS_META[health?.evaluation_status] ||
        EVAL_STATUS_META.model_unavailable;
  const mon = health?.monitoring;
  const modelLat = mon?.model_inference_latency_ms;

  return (
    <div className="rounded-xl border border-tm-border bg-tm-card p-4 space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-tm-purple/35 bg-tm-purple/10 text-tm-purple-light">
            <BrainCircuit aria-hidden="true" className="h-4 w-4" />
          </div>
          <div>
            <h3 className="text-xs font-semibold text-tm-text">
              AI Text Detection Model Status
            </h3>
            <p className="text-[11px] text-tm-muted">
              {health?.architecture || "tfidf_stylometric_logreg"} · Engine v
              {health?.engine_version || "1.0.0"}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <StatusBadge
            status={isLoading ? "checking" : evalMeta.badgeStatus}
            label={isLoading ? "Checking..." : evalMeta.label}
          />
          {!externalHealth && (
            <button
              type="button"
              onClick={fetchHealth}
              disabled={isLoading}
              aria-label="Refresh model status"
              className="rounded-lg border border-tm-border bg-tm-elevated p-1.5 text-tm-muted transition hover:border-tm-purple/45 hover:text-tm-text disabled:opacity-50"
            >
              <RefreshCw
                aria-hidden="true"
                className={`h-3.5 w-3.5 ${isLoading ? "animate-spin" : ""}`}
              />
            </button>
          )}
        </div>
      </div>

      {error ? (
        <div className="flex items-start gap-2 rounded-lg border border-rose-500/35 bg-rose-500/10 p-2.5 text-xs text-rose-200">
          <AlertCircle aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{error}</span>
        </div>
      ) : (
        health && (
          <>
            <div className={`rounded-lg border p-3 text-xs leading-relaxed ${evalMeta.tone}`}>
              <div className="flex items-start gap-2">
                {health.model_available ? (
                  <CheckCircle2
                    aria-hidden="true"
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-300"
                  />
                ) : (
                  <Info
                    aria-hidden="true"
                    className="mt-0.5 h-3.5 w-3.5 shrink-0 text-tm-purple-light"
                  />
                )}
                <div>
                  {health.integrity_healthy === false ? (
                    <p>
                      <strong className="font-semibold text-rose-100">
                        Model Integrity Guard Triggered:{" "}
                      </strong>
                      SHA-256 artifact, manifest, or registry verification failed.
                      ML predictions are safely blocked while deterministic NLP
                      feature measurements remain available.
                    </p>
                  ) : health.model_available ? (
                    <p>
                      Classifier v{health.model_version || "1.0.0"}
                      {health.dataset_version ? ` (${health.dataset_version})` : ""} loaded for{" "}
                      <strong className="font-semibold text-tm-text">
                        {health.available_model_languages.join(", ")}
                      </strong>
                      .{" "}
                      {health.evaluation_status === "trained_and_evaluated"
                        ? "Independent held-out evaluation metrics verified."
                        : "Held-out test evaluation is incomplete; confidence bands are withheld."}
                      {Array.isArray(health.supported_languages) &&
                        health.supported_languages.length >
                          health.available_model_languages.length && (
                          <span>
                            {" "}
                            Untrained tracks (
                            {health.supported_languages
                              .filter(
                                (l) => !health.available_model_languages.includes(l)
                              )
                              .join(", ")}
                            ) return{" "}
                            <span className="font-mono text-[11px]">
                              Model unavailable
                            </span>{" "}
                            without fake scores.
                          </span>
                        )}
                    </p>
                  ) : (
                    <p>
                      <strong className="font-semibold text-tm-text">
                        Honest Untrained Baseline:{" "}
                      </strong>
                      No trained `.joblib` classifier is installed yet. Linguistic,
                      stylometric, and repetition features run live, and no fake ML
                      scores are fabricated.
                    </p>
                  )}
                </div>
              </div>
            </div>

            {!compact && health.per_language_models && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3 text-xs">
                {["bangla", "english", "mixed"].map((lang) => {
                  const info = health.per_language_models[lang];
                  if (!info) return null;
                  const langMeta =
                    EVAL_STATUS_META[info.evaluation_status] ||
                    EVAL_STATUS_META.model_unavailable;
                  const metrics = info.evaluation_metrics;

                  return (
                    <div
                      key={lang}
                      className="rounded-lg border border-tm-border bg-tm-bg/60 p-2.5 space-y-1.5"
                    >
                      <div className="flex items-center justify-between gap-1.5">
                        <span className="font-semibold text-tm-text">
                          {LANGUAGE_LABELS[lang] || lang}
                        </span>
                        <StatusBadge
                          status={
                            info.training_status === "load_failed"
                              ? "disconnected"
                              : langMeta.badgeStatus
                          }
                          label={
                            info.predict_ready
                              ? "Verified & Active"
                              : info.available
                              ? "Eval Incomplete"
                              : info.training_status === "load_failed"
                              ? "Integrity Failed"
                              : "Untrained"
                          }
                        />
                      </div>
                      <p className="text-[11px] text-tm-muted leading-snug">
                        {metrics && metrics.status === "evaluated"
                          ? `v${info.model_version || "1.0.0"}${
                              info.dataset_version ? ` · ${info.dataset_version}` : ""
                            } · Held-out F1: ${Number(metrics.f1_score).toFixed(
                              3
                            )} · Acc: ${Number(metrics.accuracy).toFixed(3)}${
                              metrics.roc_auc != null
                                ? ` · AUC: ${Number(metrics.roc_auc).toFixed(3)}`
                                : ""
                            }${
                              metrics.brier_score != null
                                ? ` · Brier: ${Number(metrics.brier_score).toFixed(3)}`
                                : ""
                            } (n=${metrics.test_sample_count})`
                          : info.available
                          ? "Model loaded · Pending held-out test report"
                          : info.message || "NLP features active · ML untrained"}
                      </p>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-tm-border pt-2.5 text-[11px] text-tm-muted">
              <div className="flex flex-wrap items-center gap-3">
                <span>
                  NLP Extractor:{" "}
                  <strong className="text-emerald-300 capitalize">
                    {health.feature_extraction_status}
                  </strong>
                </span>
                <span>
                  SHA-256 Integrity:{" "}
                  <strong
                    className={
                      health.integrity_healthy === false
                        ? "text-rose-300"
                        : "text-emerald-300"
                    }
                  >
                    {health.integrity_healthy === false ? "Failed" : "Verified"}
                  </strong>
                </span>
                {mon && (
                  <span>
                    ML Runs:{" "}
                    <strong className="text-tm-text">
                      {mon.evaluated_predictions ?? 0}
                    </strong>
                    {modelLat?.avg_ms != null && (
                      <>
                        {" "}
                        · Latency:{" "}
                        <strong className="text-tm-text">
                          {modelLat.avg_ms} ms avg
                          {modelLat.p95_ms != null
                            ? ` (${modelLat.p95_ms} ms p95)`
                            : ""}
                        </strong>
                      </>
                    )}
                  </span>
                )}
              </div>
              {health.thresholds && (
                <span>
                  Min words:{" "}
                  <strong className="text-tm-text">
                    {health.thresholds.min_document_words}
                  </strong>{" "}
                  · Full context:{" "}
                  <strong className="text-tm-text">
                    {health.thresholds.recommended_document_words}+
                  </strong>
                </span>
              )}
            </div>
          </>
        )
      )}
    </div>
  );
}
