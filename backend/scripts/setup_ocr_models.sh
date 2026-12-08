#!/usr/bin/env bash
# Download and verify official Tesseract traineddata models (tessdata_best by default).
# Usage:
#   ./backend/scripts/setup_ocr_models.sh
#   TESSDATA_VARIANT=fast ./backend/scripts/setup_ocr_models.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
VARIANT="${TESSDATA_VARIANT:-best}"
TARGET_DIR="${TESSDATA_DIR:-${BACKEND_DIR}/models/tessdata}"

if [[ "${VARIANT}" == "fast" ]]; then
  BASE_URL="https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/main"
else
  VARIANT="best"
  BASE_URL="https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/main"
fi

mkdir -p "${TARGET_DIR}"
chmod 700 "${TARGET_DIR}" 2>/dev/null || true

MODELS=("eng.traineddata" "ben.traineddata" "osd.traineddata")
MANIFEST_PATH="${TARGET_DIR}/manifest.json"
MIN_BYTES=500000

echo "=== TrustMatrix AI OCR Model Setup ==="
echo "Variant     : tessdata_${VARIANT}"
echo "Target Dir  : ${TARGET_DIR}"

sha256_file() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    sha256sum "$1" | awk '{print $1}'
  fi
}

for model in "${MODELS[@]}"; do
  dest="${TARGET_DIR}/${model}"
  url="${BASE_URL}/${model}"

  if [[ -f "${dest}" ]]; then
    existing_size=$(wc -c < "${dest}" | tr -d ' ')
    if [[ "${existing_size}" -ge "${MIN_BYTES}" ]]; then
      existing_hash=$(sha256_file "${dest}")
      echo "[SKIP] ${model} already present (${existing_size} bytes, sha256=${existing_hash:0:16}...)"
      continue
    fi
    echo "[WARN] Existing ${model} is incomplete (${existing_size} bytes). Re-downloading..."
    rm -f "${dest}"
  fi

  tmp_dest="${dest}.part"
  rm -f "${tmp_dest}"
  echo "[DOWN] Downloading ${url} ..."
  curl -fL --retry 3 --connect-timeout 20 -o "${tmp_dest}" "${url}"

  dl_size=$(wc -c < "${tmp_dest}" | tr -d ' ')
  if [[ "${dl_size}" -lt "${MIN_BYTES}" ]]; then
    rm -f "${tmp_dest}"
    echo "[ERROR] Downloaded ${model} is unexpectedly small (${dl_size} bytes)." >&2
    exit 1
  fi

  mv "${tmp_dest}" "${dest}"
  chmod 600 "${dest}" 2>/dev/null || true
  dl_hash=$(sha256_file "${dest}")
  echo "[OK]   ${model} saved (${dl_size} bytes, sha256=${dl_hash})"
done

# Write manifest recording URLs, sizes, and SHA-256 digests
{
  echo "{"
  echo "  \"variant\": \"tessdata_${VARIANT}\","
  echo "  \"generated_at_utc\": \"$(date -u +"%Y-%m-%dT%H:%M:%SZ")\","
  echo "  \"models\": {"
  for i in "${!MODELS[@]}"; do
    m="${MODELS[$i]}"
    p="${TARGET_DIR}/${m}"
    sz=$(wc -c < "${p}" | tr -d ' ')
    h=$(sha256_file "${p}")
    comma=","
    if [[ "$i" -eq $((${#MODELS[@]} - 1)) ]]; then
      comma=""
    fi
    echo "    \"${m}\": { \"url\": \"${BASE_URL}/${m}\", \"size_bytes\": ${sz}, \"sha256\": \"${h}\" }${comma}"
  done
  echo "  }"
  echo "}"
} > "${MANIFEST_PATH}"

echo "=== Manifest written to ${MANIFEST_PATH} ==="
