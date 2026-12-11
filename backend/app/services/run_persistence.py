"""Compensate failed multi-collection writes without touching earlier analysis runs."""

from contextlib import contextmanager
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)


@contextmanager
def persist_run(db, *, scan_id, run_id, collections, status_field, error_field,
                run_field="run_id"):
    """Roll back only the fresh run UUID and preserve the original exception on failure."""
    try:
        yield
    except Exception:
        for name in collections:
            try:
                db[name].delete_many({"scan_id": scan_id, run_field: run_id})
            except Exception as cleanup_error:
                logger.warning("Run cleanup unavailable (%s).", type(cleanup_error).__name__)
        try:
            db["scans"].update_one({"scan_id": scan_id}, {"$set": {
                status_field: "failed",
                error_field: "Analysis results could not be saved. Please retry.",
                "updated_at": datetime.now(timezone.utc),
            }})
        except Exception as state_error:
            logger.warning("Run status update unavailable (%s).", type(state_error).__name__)
        raise
