"""Health check endpoint verifying API and MongoDB availability."""

from fastapi import APIRouter, Response, status

from app.config import get_settings
from app.database import verify_mongodb_connection

router = APIRouter(prefix="/api/v1", tags=["Health"])


@router.get("/health")
def health_check(response: Response) -> dict:
    """Return application status and live MongoDB connectivity state."""
    settings = get_settings()
    db_connected = verify_mongodb_connection()

    if not db_connected:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "application": settings.app_name,
            "status": "unhealthy",
            "database": "disconnected",
            "version": settings.app_version,
        }

    return {
        "application": settings.app_name,
        "status": "healthy",
        "database": "connected",
        "version": settings.app_version,
    }
