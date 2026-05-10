"""Shared exception handler factory for service sub-applications."""
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.exceptions import (
    ConflictError,
    DomainError,
    NotFoundError,
    PermissionError as DomainPermissionError,
    ValidationError as DomainValidationError,
)

logger = logging.getLogger(__name__)


async def domain_exception_handler(request: Request, exc: DomainError) -> JSONResponse:
    """Map domain exceptions to appropriate HTTP status codes."""
    status_map = {
        NotFoundError: 404,
        ConflictError: 409,
        DomainPermissionError: 403,
        DomainValidationError: 422,
    }
    status_code = status_map.get(type(exc), 500)
    return JSONResponse(
        status_code=status_code,
        content={"detail": exc.message, "code": exc.code},
    )


async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Global exception handler that sanitizes errors in production."""
    logger.exception("Unhandled exception in %s %s", request.method, request.url.path)

    from core.infrastructure.config import settings

    if settings.debug:
        detail = f"Internal server error: {str(exc)[:200]}"
    else:
        detail = "Internal server error"

    return JSONResponse(
        status_code=500,
        content={"detail": detail},
    )


def register_domain_handlers(app: FastAPI) -> None:
    """Register standard exception handlers on a FastAPI sub-application.

    Registers both the DomainError handler (for 404/409/403/422 mapping)
    and a general Exception handler (for 500 catch-all).
    """
    app.add_exception_handler(DomainError, domain_exception_handler)
    app.add_exception_handler(Exception, global_exception_handler)
