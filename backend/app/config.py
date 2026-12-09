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
DEFAULT_KNOWLEDGE_SOURCE_DIR = PROJECT_ROOT / "backend" / "data" / "knowledge" / "sources"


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

    # Phase 9 Knowledge Base & RAG foundation (lexical retrieval; ingestion via CLI only)
    knowledge_source_dir: Path = DEFAULT_KNOWLEDGE_SOURCE_DIR
    knowledge_chunk_size_chars: int = 1200
    knowledge_chunk_overlap_chars: int = 200
    knowledge_max_source_size_mb: int = 20
    knowledge_search_max_top_k: int = 20

    # Phase 12 Barcode Intelligence: optional public product catalog lookup (Open Food Facts)
    barcode_catalog_enabled: bool = True
    barcode_catalog_timeout_seconds: float = 4.0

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
    def knowledge_max_source_size_bytes(self) -> int:
        """Return maximum allowed knowledge source size in bytes."""
        return self.knowledge_max_source_size_mb * 1024 * 1024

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

    @field_validator("knowledge_chunk_size_chars")
    @classmethod
    def validate_knowledge_chunk_size(cls, value: int) -> int:
        """Keep knowledge chunks large enough for context and small enough for precise citations."""
        if value < 200 or value > 8000:
            raise ValueError("KNOWLEDGE_CHUNK_SIZE_CHARS must be between 200 and 8000.")
        return value

    @field_validator("knowledge_chunk_overlap_chars")
    @classmethod
    def validate_knowledge_chunk_overlap(cls, value: int, info) -> int:
        """Overlap must be non-negative and strictly smaller than half the chunk size."""
        chunk_size = info.data.get("knowledge_chunk_size_chars", 1200)
        if value < 0 or value * 2 >= chunk_size:
            raise ValueError(
                "KNOWLEDGE_CHUNK_OVERLAP_CHARS must be >= 0 and less than half of KNOWLEDGE_CHUNK_SIZE_CHARS."
            )
        return value

    @field_validator("knowledge_max_source_size_mb")
    @classmethod
    def validate_knowledge_max_source_size(cls, value: int) -> int:
        """Bound knowledge source file size to protect parsing memory."""
        if value < 1 or value > 100:
            raise ValueError("KNOWLEDGE_MAX_SOURCE_SIZE_MB must be between 1 and 100.")
        return value

    @field_validator("knowledge_search_max_top_k")
    @classmethod
    def validate_knowledge_search_max_top_k(cls, value: int) -> int:
        """Bound the maximum number of retrieved chunks per search."""
        if value < 1 or value > 100:
            raise ValueError("KNOWLEDGE_SEARCH_MAX_TOP_K must be between 1 and 100.")
        return value

    @field_validator("barcode_catalog_timeout_seconds")
    @classmethod
    def validate_barcode_catalog_timeout(cls, value: float) -> float:
        """Keep catalog lookups short so an unresponsive catalog cannot stall an analysis."""
        if value <= 0 or value > 15:
            raise ValueError("BARCODE_CATALOG_TIMEOUT_SECONDS must be greater than 0 and at most 15.")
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
