"""Strict file validation: filename, extension, MIME consistency, magic bytes, and ZIP bomb defense."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
import shutil
import zipfile

from lxml import etree
from PIL import Image, UnidentifiedImageError

from app.schemas.scan import InputType

ALLOWED_EXTENSIONS: dict[str, tuple[InputType, set[str]]] = {
    ".pdf": (
        InputType.document,
        {"application/pdf", "application/x-pdf"},
    ),
    ".docx": (
        InputType.document,
        {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        },
    ),
    ".jpg": (
        InputType.image,
        {"image/jpeg", "image/jpg", "image/pjpeg"},
    ),
    ".jpeg": (
        InputType.image,
        {"image/jpeg", "image/jpg", "image/pjpeg"},
    ),
    ".png": (
        InputType.image,
        {"image/png", "image/x-png"},
    ),
}

MAX_IMAGE_PIXELS = 80_000_000
MAX_ZIP_ENTRIES = 2000
MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB
MAX_ZIP_COMPRESSION_RATIO = 100.0
RATIO_CHECK_MIN_UNCOMPRESSED = 65_536  # 64 KB


class FileValidationError(ValueError):
    """Raised when an uploaded file fails security or format validation."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ValidatedFileInfo:
    """Validated metadata returned after inspecting file name, MIME, and magic bytes."""

    sanitized_filename: str
    extension: str
    detected_content_type: str
    input_type: InputType
    size_bytes: int


def sanitize_and_validate_filename(raw_filename: str | None) -> tuple[str, str]:
    """Validate and clean the user-supplied filename, rejecting path traversal."""
    if not raw_filename or not raw_filename.strip():
        raise FileValidationError("A valid filename is required.", status_code=400)

    if "\x00" in raw_filename or any(ord(ch) < 32 for ch in raw_filename):
        raise FileValidationError(
            "Filename contains invalid control characters.", status_code=400
        )

    if (
        ".." in raw_filename
        or raw_filename.startswith(("/", "\\"))
        or "/" in raw_filename
        or "\\" in raw_filename
    ):
        raise FileValidationError(
            "Invalid filename: path traversal or directory components are not permitted.",
            status_code=400,
        )

    cleaned = raw_filename.strip()
    if len(cleaned) > 255:
        raise FileValidationError(
            "Filename exceeds the maximum length of 255 characters.", status_code=400
        )

    dot_index = cleaned.rfind(".")
    if dot_index <= 0 or dot_index == len(cleaned) - 1:
        raise FileValidationError(
            "Filename must include a valid file extension (.pdf, .docx, .jpg, .jpeg, .png).",
            status_code=415,
        )

    extension = cleaned[dot_index:].lower()
    return cleaned, extension


def _check_legacy_doc_support() -> None:
    """Explicitly report legacy .doc status unless a safe converter is configured."""
    converter = shutil.which("soffice") or shutil.which("libreoffice")
    if not converter:
        raise FileValidationError(
            "Legacy .doc format is not supported because LibreOffice conversion is not installed on this system. Please save the document as .docx or .pdf and upload again.",
            status_code=415,
        )
    raise FileValidationError(
        "Legacy .doc automatic conversion is disabled in Phase 4 for macro safety. Please export your document as .docx or .pdf.",
        status_code=415,
    )


def _validate_pdf_bytes(data: bytes) -> str:
    """Validate PDF header magic bytes and basic structural markers."""
    if len(data) < 32 or not data.startswith(b"%PDF-"):
        raise FileValidationError(
            "Invalid PDF signature: file does not begin with a %PDF- header.",
            status_code=400,
        )

    header_prefix = data[:10]
    if not (
        header_prefix.startswith(b"%PDF-1.") or header_prefix.startswith(b"%PDF-2.")
    ):
        raise FileValidationError(
            "Unsupported or corrupted PDF version header.", status_code=400
        )

    tail = data[-2048:]
    if b"%%EOF" not in tail or b"obj" not in data or b"endobj" not in data:
        raise FileValidationError(
            "Corrupted or incomplete PDF file (missing object structure or %%EOF marker).",
            status_code=400,
        )

    return "application/pdf"


def _validate_image_bytes(data: bytes, expected_ext: str) -> str:
    """Validate JPEG/PNG magic bytes and decode structure safely via Pillow."""
    if expected_ext in {".jpg", ".jpeg"}:
        if len(data) < 4 or not data.startswith(b"\xff\xd8\xff"):
            raise FileValidationError(
                "Invalid JPEG signature: file header does not match JPEG magic bytes.",
                status_code=400,
            )
        expected_pil_format = "JPEG"
        detected_mime = "image/jpeg"
    elif expected_ext == ".png":
        if len(data) < 8 or not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise FileValidationError(
                "Invalid PNG signature: file header does not match PNG magic bytes.",
                status_code=400,
            )
        expected_pil_format = "PNG"
        detected_mime = "image/png"
    else:
        raise FileValidationError("Unsupported image extension.", status_code=415)

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(BytesIO(data)) as img:
            if img.format != expected_pil_format:
                raise FileValidationError(
                    f"Image content format ({img.format}) does not match extension ({expected_ext}).",
                    status_code=400,
                )
            width, height = img.size
            if width <= 0 or height <= 0 or (width * height) > MAX_IMAGE_PIXELS:
                raise FileValidationError(
                    "Image dimensions exceed safe processing limits.",
                    status_code=400,
                )
            img.verify()
    except FileValidationError:
        raise
    except Image.DecompressionBombError as exc:
        raise FileValidationError(
            "Image rejected: decompression bomb threshold exceeded.", status_code=400
        ) from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise FileValidationError(
            "Corrupted or unreadable image file.", status_code=400
        ) from exc

    return detected_mime


def _validate_safe_xml(xml_bytes: bytes, label: str) -> None:
    """Reject DTD entity expansion attacks and malformed XML in DOCX files."""
    try:
        parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
        root = etree.fromstring(xml_bytes, parser=parser)
        if root.getroottree().docinfo.doctype:
            raise FileValidationError(
                f"DOCX rejected: unsafe XML DOCTYPE/ENTITY declaration in {label}.",
                status_code=400,
            )
    except etree.XMLSyntaxError as exc:
        raise FileValidationError(
            f"Malformed DOCX XML structure in {label}.", status_code=400
        ) from exc


def _validate_docx_bytes(data: bytes) -> str:
    """Validate DOCX ZIP container, ZIP-bomb thresholds, and required OOXML files."""
    if len(data) < 4 or not data.startswith(b"PK\x03\x04"):
        raise FileValidationError(
            "Invalid DOCX signature: file is not a valid ZIP-based Office Open XML package.",
            status_code=400,
        )

    try:
        with zipfile.ZipFile(BytesIO(data), mode="r") as archive:
            infos = archive.infolist()
            if len(infos) == 0:
                raise FileValidationError("DOCX archive is empty.", status_code=400)

            if len(infos) > MAX_ZIP_ENTRIES:
                raise FileValidationError(
                    f"DOCX archive rejected: exceeds maximum entry count ({MAX_ZIP_ENTRIES}).",
                    status_code=400,
                )

            total_uncompressed = 0
            total_compressed = 0
            entry_names: set[str] = set()

            for info in infos:
                norm_path = PurePosixPath(info.filename)
                if (
                    info.filename.startswith(("/", "\\"))
                    or ".." in norm_path.parts
                    or "\\" in info.filename
                ):
                    raise FileValidationError(
                        "DOCX archive contains unsafe entry paths.", status_code=400
                    )

                entry_names.add(info.filename)
                total_uncompressed += info.file_size
                total_compressed += max(info.compress_size, 1)

                if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                    raise FileValidationError(
                        "DOCX archive rejected: uncompressed size exceeds safety limit (potential ZIP bomb).",
                        status_code=400,
                    )

                if info.file_size >= RATIO_CHECK_MIN_UNCOMPRESSED:
                    entry_ratio = info.file_size / max(info.compress_size, 1)
                    if entry_ratio > MAX_ZIP_COMPRESSION_RATIO:
                        raise FileValidationError(
                            "DOCX archive rejected: excessive compression ratio detected (potential ZIP bomb).",
                            status_code=400,
                        )

            if total_uncompressed >= RATIO_CHECK_MIN_UNCOMPRESSED:
                overall_ratio = total_uncompressed / max(total_compressed, 1)
                if overall_ratio > MAX_ZIP_COMPRESSION_RATIO:
                    raise FileValidationError(
                        "DOCX archive rejected: overall compression ratio exceeds safety threshold.",
                        status_code=400,
                    )

            required_entries = {"[Content_Types].xml", "word/document.xml"}
            if not required_entries.issubset(entry_names):
                raise FileValidationError(
                    "Invalid DOCX package: missing required [Content_Types].xml or word/document.xml.",
                    status_code=400,
                )

            # Reject macro-enabled documents disguised as .docx
            if "word/vbaProject.bin" in entry_names:
                raise FileValidationError(
                    "Macro-enabled Word documents (VBA macros) are not permitted for security reasons.",
                    status_code=400,
                )

            content_types_xml = archive.read("[Content_Types].xml")
            document_xml = archive.read("word/document.xml")
            _validate_safe_xml(content_types_xml, "[Content_Types].xml")
            _validate_safe_xml(document_xml, "word/document.xml")

    except FileValidationError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, KeyError) as exc:
        raise FileValidationError(
            "Corrupted or unreadable DOCX archive.", status_code=400
        ) from exc

    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def validate_uploaded_file(
    raw_filename: str | None,
    declared_content_type: str | None,
    data: bytes,
    max_size_bytes: int,
) -> ValidatedFileInfo:
    """Run complete multi-layer validation on an uploaded file buffer."""
    sanitized_filename, extension = sanitize_and_validate_filename(raw_filename)

    if extension == ".doc":
        _check_legacy_doc_support()

    if extension not in ALLOWED_EXTENSIONS:
        raise FileValidationError(
            f"Unsupported file type '{extension}'. Supported formats: PDF, DOCX, JPG, JPEG, PNG.",
            status_code=415,
        )

    size_bytes = len(data)
    if size_bytes == 0:
        raise FileValidationError("Uploaded file is empty (0 bytes).", status_code=400)

    if size_bytes > max_size_bytes:
        max_mb = round(max_size_bytes / (1024 * 1024), 1)
        raise FileValidationError(
            f"File exceeds the maximum allowed upload size of {max_mb:g} MB.",
            status_code=413,
        )

    input_type, allowed_mimes = ALLOWED_EXTENSIONS[extension]

    normalized_mime = (declared_content_type or "").split(";")[0].strip().lower()
    if (
        normalized_mime
        and normalized_mime != "application/octet-stream"
        and normalized_mime not in allowed_mimes
    ):
        raise FileValidationError(
            f"MIME type mismatch: browser declared '{normalized_mime}' for a '{extension}' file.",
            status_code=415,
        )

    if extension == ".pdf":
        detected_mime = _validate_pdf_bytes(data)
    elif extension == ".docx":
        detected_mime = _validate_docx_bytes(data)
    else:
        detected_mime = _validate_image_bytes(data, extension)

    return ValidatedFileInfo(
        sanitized_filename=sanitized_filename,
        extension=extension,
        detected_content_type=detected_mime,
        input_type=input_type,
        size_bytes=size_bytes,
    )
