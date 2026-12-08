"""TrustMatrix AI — Phase 5 OCR Evaluation Script (CER, WER, Processing Time, Empty Rate).

Renders real printed Bangla, printed English, and mixed Bangla-English samples using
HarfBuzz/Pango shaping (`pango-view`) into a temporary directory, runs the actual
Tesseract 5 (`tessdata_best`) OCR pipeline, and computes real Character Error Rate (CER)
and Word Error Rate (WER) without fabricating results.

Handwriting categories are explicitly reported as NOT_VERIFIED when the experimental
handwriting provider is unconfigured and no verified ground-truth handwriting dataset exists.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.ocr import (  # noqa: E402
    get_ocr_engine_health,
    normalize_ocr_text,
    run_ocr_on_image_file,
)


def levenshtein_distance(seq_a, seq_b) -> int:
    """Compute exact Levenshtein edit distance between two sequences."""
    len_a, len_b = len(seq_a), len(seq_b)
    if len_a == 0:
        return len_b
    if len_b == 0:
        return len_a

    prev = list(range(len_b + 1))
    for i, item_a in enumerate(seq_a, start=1):
        curr = [i] + [0] * len_b
        for j, item_b in enumerate(seq_b, start=1):
            cost = 0 if item_a == item_b else 1
            curr[j] = min(
                prev[j] + 1,       # deletion
                curr[j - 1] + 1,   # insertion
                prev[j - 1] + cost # substitution
            )
        prev = curr
    return prev[len_b]


def compute_cer(ground_truth: str, hypothesis: str) -> float:
    """Compute Character Error Rate (CER) on NFC-normalized strings."""
    gt = normalize_ocr_text(ground_truth)
    hyp = normalize_ocr_text(hypothesis)
    if not gt:
        return 0.0 if not hyp else 1.0
    return round(levenshtein_distance(list(gt), list(hyp)) / len(gt), 4)


def compute_wer(ground_truth: str, hypothesis: str) -> float:
    """Compute Word Error Rate (WER) on whitespace-tokenized strings."""
    gt_words = normalize_ocr_text(ground_truth).split()
    hyp_words = normalize_ocr_text(hypothesis).split()
    if not gt_words:
        return 0.0 if not hyp_words else 1.0
    return round(levenshtein_distance(gt_words, hyp_words) / len(gt_words), 4)


PRINTED_BENCHMARK_SAMPLES = [
    {
        "sample_id": "bn_printed_01",
        "image_path": "synthetic_rendered/bn_printed_01.png",
        "language": "Bangla",
        "ocr_lang": "bn",
        "writing_type": "printed",
        "font": "Kohinoor Bangla 22",
        "ground_truth": "বাংলাদেশে ডিজিটাল নিরাপত্তা এবং জালিয়াতি প্রতিরোধ অত্যন্ত গুরুত্বপূর্ণ।",
    },
    {
        "sample_id": "bn_printed_02",
        "image_path": "synthetic_rendered/bn_printed_02.png",
        "language": "Bangla",
        "ocr_lang": "bn",
        "writing_type": "printed",
        "font": "Kohinoor Bangla 22",
        "ground_truth": "বিশ্ববিদ্যালয়ের শিক্ষার্থীদের জন্য সঠিক নথি যাচাইকরণ প্রক্রিয়া প্রয়োজন।",
    },
    {
        "sample_id": "bn_printed_03",
        "image_path": "synthetic_rendered/bn_printed_03.png",
        "language": "Bangla",
        "ocr_lang": "bn",
        "writing_type": "printed",
        "font": "Kohinoor Bangla 22",
        "ground_truth": "চালান নম্বর ২০২৬ এবং মোট পরিমাণ ১২৩৪৫ টাকা নির্ধারিত হয়েছে।",
    },
    {
        "sample_id": "en_printed_01",
        "image_path": "synthetic_rendered/en_printed_01.png",
        "language": "English",
        "ocr_lang": "en",
        "writing_type": "printed",
        "font": "Helvetica 22",
        "ground_truth": "Digital trust platforms require transparent evidence and verifiable processing pipelines.",
    },
    {
        "sample_id": "en_printed_02",
        "image_path": "synthetic_rendered/en_printed_02.png",
        "language": "English",
        "ocr_lang": "en",
        "writing_type": "printed",
        "font": "Helvetica 22",
        "ground_truth": "Invoice reference 2026-8841 issued on December 7 for document inspection.",
    },
    {
        "sample_id": "en_printed_03",
        "image_path": "synthetic_rendered/en_printed_03.png",
        "language": "English",
        "ocr_lang": "en",
        "writing_type": "printed",
        "font": "Helvetica 22",
        "ground_truth": "Missing file metadata alone must never be treated as proof of forgery.",
    },
    {
        "sample_id": "mixed_printed_01",
        "image_path": "synthetic_rendered/mixed_printed_01.png",
        "language": "Mixed",
        "ocr_lang": "auto",
        "writing_type": "printed",
        "font": "Kohinoor Bangla 22",
        "ground_truth": "বাংলাদেশে ডিজিটাল নিরাপত্তা এবং Digital Trust পরীক্ষা ১২৩৪৫",
    },
    {
        "sample_id": "mixed_printed_02",
        "image_path": "synthetic_rendered/mixed_printed_02.png",
        "language": "Mixed",
        "ocr_lang": "auto",
        "writing_type": "printed",
        "font": "Kohinoor Bangla 22",
        "ground_truth": "FastAPI এবং MongoDB ব্যবহার করে নথি সংরক্ষণ করা হয়েছে।",
    },
    {
        "sample_id": "mixed_printed_03",
        "image_path": "synthetic_rendered/mixed_printed_03.png",
        "language": "Mixed",
        "ocr_lang": "auto",
        "writing_type": "printed",
        "font": "Kohinoor Bangla 22",
        "ground_truth": "Report ID 4092 তারিখ ৭ ডিসেম্বর ২০২৬ যাচাই সম্পন্ন।",
    },
]


def _render_text_image(text: str, font: str, output_path: Path) -> None:
    pango_bin = shutil.which("pango-view")
    if not pango_bin:
        raise RuntimeError(
            "pango-view is required to render properly shaped Bangla evaluation samples."
        )
    subprocess.run(
        [
            pango_bin,
            "--no-display",
            "--background=white",
            "--foreground=black",
            "--margin=36",
            "--dpi=200",
            f"--font={font}",
            "-t",
            text,
            "-o",
            str(output_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def run_evaluation() -> dict:
    health = get_ocr_engine_health()
    if not health["ready"]:
        raise RuntimeError(f"OCR engine is not ready: {health}")

    sample_results: list[dict] = []
    by_category: dict[str, list[dict]] = {
        "Printed Bangla": [],
        "Printed English": [],
        "Mixed Bangla-English": [],
    }

    with tempfile.TemporaryDirectory(prefix="trustmatrix_ocr_eval_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        for item in PRINTED_BENCHMARK_SAMPLES:
            img_file = tmp_path / f"{item['sample_id']}.png"
            _render_text_image(item["ground_truth"], item["font"], img_file)
            page = run_ocr_on_image_file(img_file, language=item["ocr_lang"])[0]

            model_output = page["extracted_text"]
            cer = compute_cer(item["ground_truth"], model_output)
            wer = compute_wer(item["ground_truth"], model_output)
            empty_result = page["word_count"] == 0

            record = {
                "sample_id": item["sample_id"],
                "image_path": item["image_path"],
                "language": item["language"],
                "writing_type": item["writing_type"],
                "ground_truth": item["ground_truth"],
                "model_output": model_output,
                "CER": cer,
                "WER": wer,
                "mean_word_confidence": page["mean_word_confidence"],
                "processing_time_ms": page["processing_time_ms"],
                "empty_result": empty_result,
            }
            sample_results.append(record)

            if item["language"] == "Bangla":
                by_category["Printed Bangla"].append(record)
            elif item["language"] == "English":
                by_category["Printed English"].append(record)
            else:
                by_category["Mixed Bangla-English"].append(record)

    category_summary: dict[str, dict] = {}
    for cat_name, items in by_category.items():
        n = len(items)
        category_summary[cat_name] = {
            "status": "EVALUATED_ON_SYNTHETIC_PRINTED_SAMPLES",
            "sample_count": n,
            "mean_cer": round(sum(x["CER"] for x in items) / n, 4),
            "mean_wer": round(sum(x["WER"] for x in items) / n, 4),
            "mean_processing_time_ms": round(
                sum(x["processing_time_ms"] for x in items) / n, 1
            ),
            "empty_result_rate": round(
                sum(1 for x in items if x["empty_result"]) / n, 4
            ),
        }

    category_summary["Bangla Handwriting"] = {
        "status": "NOT VERIFIED",
        "sample_count": 0,
        "mean_cer": None,
        "mean_wer": None,
        "mean_processing_time_ms": None,
        "empty_result_rate": None,
        "reason": "Handwriting OCR adapter (Orus-OCR-V0) is experimental and disabled by default (non-commercial license); no verified Bangla handwriting ground-truth dataset is bundled.",
    }
    category_summary["English Handwriting"] = {
        "status": "NOT VERIFIED",
        "sample_count": 0,
        "mean_cer": None,
        "mean_wer": None,
        "mean_processing_time_ms": None,
        "empty_result_rate": None,
        "reason": "Handwriting OCR adapter (Orus-OCR-V0) is experimental and disabled by default (non-commercial license); no verified English handwriting ground-truth dataset is bundled.",
    }

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "engine": {
            "tesseract_version": health["tesseract_version"],
            "tessdata_variant": health["tessdata_variant"],
            "handwriting_status": health["handwriting"]["status"],
        },
        "disclaimer": (
            "Printed benchmarks below are measured on clean rendered digital images "
            "(9 samples total) to verify functional end-to-end recognition. Real-world "
            "low-resolution scans, camera glare, skew, and noisy photocopies will yield "
            "higher CER/WER than clean rendered samples. Do not cite these small-sample "
            "results as general real-world 90-95% accuracy claims."
        ),
        "category_summary": category_summary,
        "samples": sample_results,
    }

    out_path = PROJECT_ROOT / "docs" / "ocr_evaluation_results.json"
    out_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    result = run_evaluation()
    print("=== TrustMatrix AI OCR Evaluation Summary ===")
    for category, metrics in result["category_summary"].items():
        if metrics["status"] == "NOT VERIFIED":
            print(f"- {category}: NOT VERIFIED ({metrics['reason']})")
        else:
            print(
                f"- {category}: n={metrics['sample_count']} | "
                f"mean CER={metrics['mean_cer']:.4f} | "
                f"mean WER={metrics['mean_wer']:.4f} | "
                f"avg time={metrics['mean_processing_time_ms']} ms | "
                f"empty rate={metrics['empty_result_rate']:.2%}"
            )
