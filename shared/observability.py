import json
import logging
import sys
from datetime import datetime, timezone
from typing import Callable, Optional

from fastapi import APIRouter, FastAPI, status
from fastapi.responses import JSONResponse

from shared.config import get_settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "service": getattr(record, "service", record.name),
            "message": record.getMessage(),
        }
        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_record)


def setup_logging(service_name: str) -> logging.Logger:
    settings = get_settings()
    logger = logging.getLogger(service_name)
    logger.setLevel(getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger


def attach_observability(
    app: FastAPI,
    service_name: str,
    readiness_check: Optional[Callable[[], bool]] = None,
) -> None:
    """Attach /health, /ready, and Prometheus /metrics endpoints to any FastAPI service."""
    settings = get_settings()
    health_router = APIRouter(tags=["Observability"])

    @health_router.get("/health")
    def health():
        return {"status": "ok", "service": service_name}

    @health_router.get("/ready")
    def ready():
        if readiness_check is None or readiness_check():
            return {"status": "ready", "service": service_name}
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "service": service_name},
        )

    app.include_router(health_router)

    if settings.ENABLE_METRICS:
        try:
            from prometheus_fastapi_instrumentator import Instrumentator

            Instrumentator(
                should_group_status_codes=False,
                excluded_handlers=["/metrics", "/health", "/ready"],
            ).instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)
        except ImportError:
            # Graceful fallback if prometheus instrumentator is not installed in minimal test env
            pass
