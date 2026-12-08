"""Application configuration loaded from the project root `.env` file."""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE_PATH = PROJECT_ROOT / ".env"
DEFAULT_STORAGE_DIR = PROJECT_ROOT / "backend" / "storage"
DEFAULT_TESSDATA_DIR = PROJECT_ROOT / "backend" / "models" / "tessdata"
DEFAULT_HANDWRITING_DIR = PROJECT_ROOT / "backend" / "models" / "orus_ocr"
DEFAULT_TEXT_DETECTION_MODEL_DIR = PROJECT_ROOT / "backend" / "models" / "text_detection"
DEFAULT_TEXT_DETECTION_DATA_DIR = PROJECT_ROOT / "backend" / "data" / "text_detection"


class Settings(BaseSettings):
    """Typed application settings loaded via pydantic-settings."""

    app_name: str = "TrustMatrix AI"
    app_version: str = "0.2.0"

    mongodb_uri: str = "mongodb://127.0.0.1:27017"
    mongodb_db_name: str = "trustmatrix"
    frontend_url: str = "http://localhost:5185"
    backend_url: str = "http://127.0.0.1:8000"

    mongo_server_selection_timeout_ms: int = 5000
    mongo_connect_timeout_ms: int = 5000
    mongo_socket_timeout_ms: int = 10000

    max_upload_size_mb: int = 20
    max_text_chars: int = 100_000
    storage_dir: Path = DEFAULT_STORAGE_DIR

    # Phase 5 OCR configuration
    tesseract_cmd: str = ""
    tessdata_dir: str = ""
    tessdata_variant: str = "best"
    pdf_ocr_dpi: int = 220
    pdf_max_pages: int = 50
    pdf_native_min_chars: int = 25
    ocr_max_blocks_per_page: int = 1500
    handwriting_ocr_enabled: bool = False
    handwriting_model_dir: Path = DEFAULT_HANDWRITING_DIR

    # Phase 7 AI Text Detection configuration
    text_detection_model_dir: str = ""
    text_detection_min_words: int = 25
    text_detection_recommended_words: int = 100
    text_detection_min_paragraph_words: int = 20
    text_detection_min_sentence_words: int = 12

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE_PATH),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def max_upload_size_bytes(self) -> int:
        """Return maximum allowed upload size in bytes."""
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def resolved_tessdata_dir(self) -> Path:
        """Return configured tessdata directory or default `backend/models/tessdata`."""
        cleaned = self.tessdata_dir.strip()
        if cleaned:
            return Path(cleaned).expanduser().resolve()
        return DEFAULT_TESSDATA_DIR.resolve()

    @property
    def resolved_text_detection_model_dir(self) -> Path:
        """Return configured Phase 7 model directory or default `backend/models/text_detection`."""
        cleaned = self.text_detection_model_dir.strip()
        if cleaned:
            return Path(cleaned).expanduser().resolve()
        return DEFAULT_TEXT_DETECTION_MODEL_DIR.resolve()

    @field_validator("mongodb_db_name")
    @classmethod
    def validate_database_name(cls, value: str) -> str:
        """Restrict every configured application database to the dedicated trustmatrix DB."""
        cleaned = value.strip()
        if cleaned != "trustmatrix":
            raise ValueError("MONGODB_DB_NAME must be exactly 'trustmatrix'.")
        return cleaned

    @field_validator("max_upload_size_mb")
    @classmethod
    def validate_max_upload_size(cls, value: int) -> int:
        """Ensure upload size limit is positive and reasonable."""
        if value < 1 or value > 200:
            raise ValueError("MAX_UPLOAD_SIZE_MB must be between 1 and 200.")
        return value

    @field_validator("max_text_chars")
    @classmethod
    def validate_max_text_chars(cls, value: int) -> int:
        """Ensure text character limit is positive."""
        if value < 10:
            raise ValueError("MAX_TEXT_CHARS must be at least 10.")
        return value

    @field_validator("pdf_ocr_dpi")
    @classmethod
    def validate_pdf_dpi(cls, value: int) -> int:
        """Keep rendering DPI within safe memory bounds."""
        if value < 72 or value > 400:
            raise ValueError("PDF_OCR_DPI must be between 72 and 400.")
        return value

    @field_validator("pdf_max_pages")
    @classmethod
    def validate_pdf_max_pages(cls, value: int) -> int:
        """Keep page limit positive and bounded."""
        if value < 1 or value > 500:
            raise ValueError("PDF_MAX_PAGES must be between 1 and 500.")
        return value


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
