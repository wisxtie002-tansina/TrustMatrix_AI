"""Secure local storage for uploads, processed images, pasted texts, and temporary files."""

from dataclasses import dataclass
import os
from pathlib import Path
import uuid

from app.services.file_processing.file_hash import compute_sha256_bytes

STORAGE_SUBDIRS: tuple[str, ...] = ("uploads", "processed", "texts", "forensics", "temp")


@dataclass(frozen=True)
class StoredFileResult:
    """Internal metadata describing a securely written file inside storage_root."""

    file_id: str
    stored_filename: str
    relative_storage_path: str
    size_bytes: int
    sha256: str


def ensure_storage_directories(storage_root: Path) -> Path:
    """Create storage subdirectories with restrictive permissions (`0o700`)."""
    resolved_root = storage_root.resolve()
    resolved_root.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(resolved_root, 0o700)
    except OSError:
        pass

    for subdir in STORAGE_SUBDIRS:
        sub_path = resolved_root / subdir
        sub_path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(sub_path, 0o700)
        except OSError:
            pass

    return resolved_root


def resolve_safe_storage_path(storage_root: Path, relative_path: str) -> Path:
    """Resolve a relative storage path and verify it stays strictly within `storage_root`."""
    if not relative_path or "\x00" in relative_path:
        raise ValueError("Invalid relative storage path.")

    if relative_path.startswith(("/", "\\")) or ".." in Path(relative_path).parts:
        raise ValueError("Path traversal outside storage root is prohibited.")

    root_resolved = storage_root.resolve()
    candidate = (root_resolved / relative_path).resolve()
    if not candidate.is_relative_to(root_resolved) or candidate == root_resolved:
        raise ValueError("Resolved path escapes configured storage root.")

    return candidate


def _atomic_write_bytes(
    data: bytes, target_subdir: str, stored_filename: str, storage_root: Path
) -> str:
    """Write bytes to `temp/` first, fsync, and atomically move to target subdir."""
    root_resolved = ensure_storage_directories(storage_root)
    temp_filename = f"{uuid.uuid4().hex}.part"
    temp_path = resolve_safe_storage_path(root_resolved, f"temp/{temp_filename}")
    relative_final = f"{target_subdir}/{stored_filename}"
    final_path = resolve_safe_storage_path(root_resolved, relative_final)

    try:
        fd = os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
            raise

        os.replace(temp_path, final_path)
        try:
            os.chmod(final_path, 0o600)
        except OSError:
            pass
        return relative_final
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)


def save_uploaded_bytes(
    data: bytes, extension: str, storage_root: Path
) -> StoredFileResult:
    """Save validated upload bytes under a randomized UUID filename in `uploads/`."""
    clean_ext = extension.lower()
    if not clean_ext.startswith("."):
        clean_ext = f".{clean_ext}"

    file_id = str(uuid.uuid4())
    stored_filename = f"{file_id}{clean_ext}"
    sha256 = compute_sha256_bytes(data)
    relative_path = _atomic_write_bytes(data, "uploads", stored_filename, storage_root)

    return StoredFileResult(
        file_id=file_id,
        stored_filename=stored_filename,
        relative_storage_path=relative_path,
        size_bytes=len(data),
        sha256=sha256,
    )


def save_processed_bytes(
    data: bytes, file_id: str, extension: str, storage_root: Path
) -> str:
    """Save a preprocessed image copy in `processed/` without touching the original."""
    clean_ext = extension.lower()
    if not clean_ext.startswith("."):
        clean_ext = f".{clean_ext}"
    stored_filename = f"{file_id}_processed{clean_ext}"
    return _atomic_write_bytes(data, "processed", stored_filename, storage_root)


def save_forensic_artifact_bytes(
    data: bytes,
    scan_id: str,
    run_id: str,
    artifact_key: str,
    extension: str,
    storage_root: Path,
) -> str:
    """Save a generated forensic visualization PNG under `forensics/` without touching the original."""
    clean_ext = extension.lower()
    if not clean_ext.startswith("."):
        clean_ext = f".{clean_ext}"
    safe_key = "".join(ch if (ch.isalnum() or ch in {"_", "-"}) else "_" for ch in artifact_key)
    stored_filename = f"{scan_id}_{run_id}_{safe_key}{clean_ext}"
    return _atomic_write_bytes(data, "forensics", stored_filename, storage_root)


def save_text_utf8(text: str, storage_root: Path) -> StoredFileResult:
    """Encode validated Bangla/English text as UTF-8 and save securely in `texts/`."""
    encoded = text.encode("utf-8")
    file_id = str(uuid.uuid4())
    stored_filename = f"{file_id}.txt"
    sha256 = compute_sha256_bytes(encoded)
    relative_path = _atomic_write_bytes(encoded, "texts", stored_filename, storage_root)

    return StoredFileResult(
        file_id=file_id,
        stored_filename=stored_filename,
        relative_storage_path=relative_path,
        size_bytes=len(encoded),
        sha256=sha256,
    )


def safe_delete_stored_file(storage_root: Path, relative_path: str | None) -> bool:
    """Safely delete a file inside `storage_root`, refusing symlinks or outside paths."""
    if not relative_path:
        return False

    try:
        target = resolve_safe_storage_path(storage_root, relative_path)
    except ValueError:
        return False

    raw_candidate = storage_root.resolve() / relative_path
    if raw_candidate.is_symlink() or not target.exists() or not target.is_file():
        return False

    target.unlink(missing_ok=True)
    return True
