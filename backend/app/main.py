"""FastAPI application entrypoint, lifespan management, CORS, and error handling."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

from app.config import get_settings
from app.database import close_mongodb_connection, connect_to_mongodb
from app.routes.dashboard import router as dashboard_router
from app.routes.forensics import router as forensics_router
from app.routes.health import router as health_router
from app.routes.image_forensics import router as image_forensics_router
from app.routes.intelligence import router as intelligence_router
from app.routes.knowledge import router as knowledge_router
from app.routes.ocr import router as ocr_router
from app.routes.risk import router as risk_router
from app.routes.barcode import router as barcode_router
from app.routes.overview import router as overview_router
from app.routes.qr import router as qr_router
from app.routes.scans import router as scans_router
from app.routes.text_detection import router as text_detection_router
from app.services.file_processing import ensure_storage_directories
from app.services.text_detection.inference_monitor import (
    install_privacy_log_filter,
    sanitize_validation_errors,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
install_privacy_log_filter()
logger = logging.getLogger(__name__)

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Manage storage initialization, MongoDB startup verification, and clean shutdown."""
    ensure_storage_directories(settings.storage_dir)
    try:
        connect_to_mongodb()
    except PyMongoError as exc:
        logger.warning(
            "Startup MongoDB connection unavailable (%s). Health check will report disconnected.",
            type(exc).__name__,
        )
    try:
        yield
    finally:
        close_mongodb_connection()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="TrustMatrix AI — Digital Trust & Fraud Intelligence Platform API",
    lifespan=lifespan,
)

allowed_origins = list(
    dict.fromkeys(
        [
            settings.frontend_url,
            "http://localhost:5185",
            "http://127.0.0.1:5185",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
def validation_exception_handler(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Return clear, structured validation error responses without echoing raw sensitive user text."""
    safe_errors = sanitize_validation_errors(jsonable_encoder(exc.errors()))
    return JSONResponse(
        status_code=422,
        content={
            "detail": "Validation error in request payload or parameters.",
            "errors": safe_errors,
        },
    )


@app.exception_handler(PyMongoError)
def pymongo_exception_handler(_request: Request, exc: PyMongoError) -> JSONResponse:
    """Handle database errors gracefully without exposing connection URIs or secrets."""
    logger.error("Database operation failed (%s).", type(exc).__name__)
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": "Database service is temporarily unavailable. Check MongoDB status.",
        },
    )


@app.get("/", tags=["Root"])
def read_root() -> dict:
    """Return basic API metadata and documentation paths."""
    return {
        "application": settings.app_name,
        "version": settings.app_version,
        "health": "/api/v1/health",
        "docs": "/docs",
    }


app.include_router(health_router)
app.include_router(scans_router)
app.include_router(dashboard_router)
app.include_router(ocr_router)
app.include_router(forensics_router)
app.include_router(image_forensics_router)
app.include_router(knowledge_router)
app.include_router(text_detection_router)
app.include_router(intelligence_router)
app.include_router(risk_router)
app.include_router(barcode_router)
app.include_router(qr_router)
app.include_router(overview_router)
