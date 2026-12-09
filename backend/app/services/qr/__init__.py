"""Phase 13 QR Code Security & Phishing Engine (offline: no URL fetching, DNS or reputation lookups)."""

from app.services.qr.emvco import analyze_emvco, crc16_ccitt_false, parse_tlv
from app.services.qr.payload_parser import classify_payload
from app.services.qr.qr_service import (
    QR_SERVICE_VERSION,
    QrAnalysisError,
    ScanNotFoundForQrError,
    UnsupportedScanForQrError,
    build_qr_analysis,
    execute_qr_analysis,
    get_latest_qr_analysis,
    get_qr_analysis,
    get_qr_capabilities,
    list_recent_qr_analyses,
)
from app.services.qr.scoring import QR_METHOD_VERSION, band_for, score_indicators
from app.services.qr.url_analyzer import analyze_url, parse_ipv4_loose, skeleton

__all__ = [
    "QR_METHOD_VERSION",
    "QR_SERVICE_VERSION",
    "QrAnalysisError",
    "ScanNotFoundForQrError",
    "UnsupportedScanForQrError",
    "analyze_emvco",
    "analyze_url",
    "band_for",
    "build_qr_analysis",
    "classify_payload",
    "crc16_ccitt_false",
    "execute_qr_analysis",
    "get_latest_qr_analysis",
    "get_qr_analysis",
    "get_qr_capabilities",
    "list_recent_qr_analyses",
    "parse_ipv4_loose",
    "parse_tlv",
    "score_indicators",
    "skeleton",
]
