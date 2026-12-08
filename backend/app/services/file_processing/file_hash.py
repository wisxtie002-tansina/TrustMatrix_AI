"""SHA-256 hashing utilities for uploaded files and UTF-8 text."""

import hashlib
from pathlib import Path


def compute_sha256_bytes(data: bytes) -> str:
    """Return the lowercase hexadecimal SHA-256 digest of a byte buffer."""
    return hashlib.sha256(data).hexdigest()


def compute_sha256_file(file_path: Path, chunk_size: int = 65536) -> str:
    """Stream a file from disk and compute its SHA-256 hexadecimal digest."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()
