"""Phase 12 Barcode Intelligence & Product Identification (EAN-13, UPC-A, Code 128)."""

from app.services.barcode.barcode_service import (
    BARCODE_SERVICE_VERSION,
    BarcodeAnalysisError,
    ScanNotFoundForBarcodeError,
    UnsupportedScanForBarcodeError,
    build_barcode_analysis,
    execute_barcode_analysis,
    get_barcode_analysis,
    get_barcode_capabilities,
    get_latest_barcode_analysis,
    list_recent_barcode_analyses,
)
from app.services.barcode.catalog import CatalogClient, clear_catalog_cache, parse_catalog_payload
from app.services.barcode.symbology import gs1_check_digit, normalize_decoded, validate_symbol

__all__ = [
    "BARCODE_SERVICE_VERSION",
    "BarcodeAnalysisError",
    "CatalogClient",
    "ScanNotFoundForBarcodeError",
    "UnsupportedScanForBarcodeError",
    "build_barcode_analysis",
    "clear_catalog_cache",
    "execute_barcode_analysis",
    "get_barcode_analysis",
    "get_barcode_capabilities",
    "get_latest_barcode_analysis",
    "gs1_check_digit",
    "list_recent_barcode_analyses",
    "normalize_decoded",
    "parse_catalog_payload",
    "validate_symbol",
]
