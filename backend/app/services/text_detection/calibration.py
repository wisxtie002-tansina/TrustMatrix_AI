"""Probability calibration, calibration diagnostics, and conservative confidence band logic."""

import math
from typing import Any

import numpy as np
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import brier_score_loss

MIN_SAMPLES_PER_CLASS_FOR_CALIBRATION = 6
PROBABILITY_MIN_CLAMP = 0.01
PROBABILITY_MAX_CLAMP = 0.99


def clamp_calibrated_probability(probability: float) -> float:
    """Clamp calibrated probability to [0.01, 0.99] so 0% or 100% certainty is never claimed."""
    if not math.isfinite(probability):
        return 0.50
    return round(max(PROBABILITY_MIN_CLAMP, min(PROBABILITY_MAX_CLAMP, float(probability))), 4)


def fit_optional_calibrator(
    base_pipeline: Any,
    train_texts: list[str],
    train_y: np.ndarray,
    val_texts: list[str] | None = None,
    val_y: np.ndarray | None = None,
    method: str = "sigmoid",
) -> tuple[CalibratedClassifierCV | None, bool, str]:
    """Fit `CalibratedClassifierCV` when sufficient validation or stratified CV data exists.

    Prefers a dedicated held-out validation split via `FrozenEstimator` so calibration
    parameters are learned strictly outside training weights and held-out test evaluation.
    """
    if val_texts is not None and val_y is not None and len(val_texts) > 0:
        unique_val, counts_val = np.unique(val_y, return_counts=True)
        if len(unique_val) == 2 and int(counts_val.min()) >= MIN_SAMPLES_PER_CLASS_FOR_CALIBRATION:
            calibrator = CalibratedClassifierCV(
                estimator=FrozenEstimator(base_pipeline),
                method=method,
            )
            calibrator.fit(val_texts, val_y)
            return (
                calibrator,
                True,
                f"Calibrated via FrozenEstimator ({method}) on {len(val_texts)} held-out validation samples.",
            )

    if val_texts is not None:
        return (None, False,
                "Dedicated validation split is too small for stable probability calibration; "
                "group-unaware training cross-validation was not substituted.")

    unique_tr, counts_tr = np.unique(train_y, return_counts=True)
    if len(unique_tr) == 2 and int(counts_tr.min()) >= MIN_SAMPLES_PER_CLASS_FOR_CALIBRATION:
        cv_folds = min(5, int(counts_tr.min()))
        if cv_folds >= 3:
            calibrator = CalibratedClassifierCV(
                estimator=clone(base_pipeline),
                method=method,
                cv=cv_folds,
            )
            calibrator.fit(train_texts, train_y)
            return (
                calibrator,
                True,
                f"Calibrated via {cv_folds}-fold Stratified CV ({method}) on training split.",
            )

    return (
        None,
        False,
        (
            f"Probability calibration skipped: at least {MIN_SAMPLES_PER_CLASS_FOR_CALIBRATION} "
            "samples per class are required."
        ),
    )


def compute_calibration_metrics(
    y_true: np.ndarray,
    prob_pos: np.ndarray,
    n_bins: int = 5,
) -> dict:
    """Compute Brier score and Expected Calibration Error (ECE) on a held-out evaluation split."""
    y_arr = np.asarray(y_true, dtype=np.int32)
    p_arr = np.asarray(prob_pos, dtype=np.float64)
    n = len(y_arr)
    if n == 0:
        return {
            "brier_score": None,
            "expected_calibration_error": None,
            "bins": [],
        }

    brier = float(brier_score_loss(y_arr, p_arr))
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    bins_report: list[dict] = []

    for idx in range(n_bins):
        low = float(edges[idx])
        high = float(edges[idx + 1])
        if idx == n_bins - 1:
            mask = (p_arr >= low) & (p_arr <= high)
        else:
            mask = (p_arr >= low) & (p_arr < high)

        count = int(mask.sum())
        if count == 0:
            continue
        mean_pred = float(p_arr[mask].mean())
        frac_pos = float(y_arr[mask].mean())
        ece += (count / n) * abs(mean_pred - frac_pos)
        bins_report.append(
            {
                "bin_range": [round(low, 2), round(high, 2)],
                "sample_count": count,
                "mean_predicted_probability": round(mean_pred, 4),
                "empirical_positive_rate": round(frac_pos, 4),
            }
        )

    return {
        "brier_score": round(brier, 4),
        "expected_calibration_error": round(float(ece), 4),
        "bins": bins_report,
    }


def resolve_confidence_band(
    calibrated_probability: float | None,
    *,
    is_calibrated: bool,
    evaluation_status: str,
    word_count: int,
    recommended_words: int = 100,
) -> tuple[str | None, str]:
    """Assign Low/Medium/High confidence ONLY when backed by calibration and held-out validation."""
    if not is_calibrated or calibrated_probability is None:
        return (
            None,
            "Confidence band is withheld because calibrated model probabilities are unavailable.",
        )

    if evaluation_status != "trained_and_evaluated":
        return (
            None,
            "Confidence band is withheld until independent held-out test evaluation is verified.",
        )

    pct = calibrated_probability * 100.0
    margin = abs(calibrated_probability - 0.5)
    if margin >= 0.30:
        if word_count >= recommended_words:
            return (
                "High",
                (
                    f"Strong statistical separation ({pct:.1f}% calibrated AI-class estimate on {word_count} words, "
                    "well outside the 35%–65% inconclusive band). Reflects similarity to benchmark distributions, "
                    "never proof of authenticity or authorship."
                ),
            )
        return (
            "Medium",
            (
                f"Capped at Medium confidence because the passage contains {word_count} words "
                f"(< {recommended_words} recommended for stable stylometry), even though the calibrated estimate is {pct:.1f}%. "
                "Statistical confidence is never proof of authorship."
            ),
        )

    if margin >= 0.15:
        return (
            "Medium",
            (
                f"Moderate separation from the calibrated boundary ({pct:.1f}% AI-class estimate). "
                "Treat as a supporting statistical signal rather than proof of human or AI authorship."
            ),
        )

    return (
        "Low",
        (
            f"Falls inside the 35%–65% conservative inconclusive zone ({pct:.1f}% AI-class estimate); "
            "linguistic signals overlap substantially between human and AI writing."
        ),
    )


def build_calibration_details(
    *,
    raw_model_score: float | None,
    calibrated_probability: float | None,
    is_calibrated: bool,
    calibration_method: str | None,
    confidence_band: str | None,
    evaluation_status: str,
    evaluation_metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build structured calibration context so probabilities are never misinterpreted as certainty."""
    if evaluation_status != "trained_and_evaluated" or raw_model_score is None:
        return {
            "status": evaluation_status,
            "is_calibrated": False,
            "method": None,
            "clamped_probability_bounds": [PROBABILITY_MIN_CLAMP, PROBABILITY_MAX_CLAMP],
            "decision_thresholds": {"human_like_max": 0.35, "ai_like_min": 0.65},
            "decision_zone": "unavailable",
            "held_out_reference": None,
            "certainty_disclaimer": (
                "No ML probability is reported when an independently evaluated classifier is unavailable."
            ),
        }

    if is_calibrated and calibrated_probability is not None:
        if calibrated_probability >= 0.65:
            zone = "ai_like_band"
        elif calibrated_probability <= 0.35:
            zone = "human_like_band"
        else:
            zone = "inconclusive_neutral_band"
    else:
        zone = "uncalibrated_log_odds"

    held_out_ref = None
    if isinstance(evaluation_metrics, dict) and evaluation_metrics.get("status") == "evaluated":
        cal_block = evaluation_metrics.get("calibration") or {}
        held_out_ref = {
            "test_sample_count": evaluation_metrics.get("test_sample_count"),
            "brier_score": evaluation_metrics.get("brier_score"),
            "expected_calibration_error": cal_block.get("expected_calibration_error"),
            "false_positive_rate": evaluation_metrics.get("false_positive_rate"),
            "false_negative_rate": evaluation_metrics.get("false_negative_rate"),
            "roc_auc": evaluation_metrics.get("roc_auc"),
        }

    return {
        "status": "calibrated_and_evaluated" if is_calibrated else "evaluated_uncalibrated",
        "is_calibrated": bool(is_calibrated),
        "method": calibration_method,
        "raw_log_odds_score": round(float(raw_model_score), 4),
        "calibrated_probability": calibrated_probability,
        "confidence_band": confidence_band,
        "clamped_probability_bounds": [PROBABILITY_MIN_CLAMP, PROBABILITY_MAX_CLAMP],
        "decision_thresholds": {"human_like_max": 0.35, "ai_like_min": 0.65},
        "decision_zone": zone,
        "held_out_reference": held_out_ref,
        "certainty_disclaimer": (
            "Calibrated probability estimates empirical class likelihood on held-out benchmark texts "
            "(clamped to 1%–99%) and must never be interpreted as proof of authenticity or AI authorship."
        ),
    }
