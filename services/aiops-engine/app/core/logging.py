"""
AIOps Engine — Structured Logging Configuration
JSON logging in production, human-readable in development.
Correlation IDs propagated through all log records.
"""

import logging
import sys
from pythonjsonlogger import jsonlogger
from app.core.config import settings


class CorrelationIdFilter(logging.Filter):
    """Inject correlation_id into every log record."""
    def filter(self, record):
        if not hasattr(record, "correlation_id"):
            record.correlation_id = "N/A"
        return True


def setup_logging():
    """Configure structured JSON logging for the AIOps Engine."""
    log_level = getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Remove default handlers
    root_logger.handlers.clear()

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)
    handler.addFilter(CorrelationIdFilter())

    if settings.DEBUG:
        # Human-readable format for local development
        fmt = logging.Formatter(
            "%(asctime)s | %(levelname)-8s | %(name)s | %(correlation_id)s | %(message)s",
            datefmt="%H:%M:%S",
        )
    else:
        # Structured JSON for production (Loki, CloudWatch)
        fmt = jsonlogger.JsonFormatter(
            fmt="%(asctime)s %(name)s %(levelname)s %(correlation_id)s %(message)s",
            rename_fields={"levelname": "level", "asctime": "timestamp"},
        )

    handler.setFormatter(fmt)
    root_logger.addHandler(handler)

    # Suppress noisy third-party loggers
    for noisy in ["urllib3", "httpx", "httpcore", "kubernetes", "chromadb"]:
        logging.getLogger(noisy).setLevel(logging.WARNING)

    logging.getLogger(__name__).info(
        "Logging configured",
        extra={"log_level": settings.LOG_LEVEL, "debug": settings.DEBUG},
    )
