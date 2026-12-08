"""Modular secure file validation, hashing, storage, and image preprocessing."""

from app.services.file_processing.file_hash import (
    compute_sha256_bytes,
    compute_sha256_file,
)
from app.services.file_processing.file_storage import (
    StoredFileResult,
    ensure_storage_directories,
    resolve_safe_storage_path,
    safe_delete_stored_file,
    save_forensic_artifact_bytes,
    save_processed_bytes,
    save_text_utf8,
    save_uploaded_bytes,
)
from app.services.file_processing.file_validator import (
    FileValidationError,
    ValidatedFileInfo,
    sanitize_and_validate_filename,
    validate_uploaded_file,
)
from app.services.file_processing.image_preprocessor import (
    PreprocessingResult,
    preprocess_uploaded_image,
)

__all__ = [
    "FileValidationError",
    "PreprocessingResult",
    "StoredFileResult",
    "ValidatedFileInfo",
    "compute_sha256_bytes",
    "compute_sha256_file",
    "ensure_storage_directories",
    "preprocess_uploaded_image",
    "resolve_safe_storage_path",
    "safe_delete_stored_file",
    "sanitize_and_validate_filename",
    "save_forensic_artifact_bytes",
    "save_processed_bytes",
    "save_text_utf8",
    "save_uploaded_bytes",
    "validate_uploaded_file",
]
