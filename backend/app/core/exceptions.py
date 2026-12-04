from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import logger
from app.services.document_crypto import (
    DocumentEncryptionConfigError,
    DocumentEncryptionError,
)


class AppError(Exception):
    """Base application error with a stable machine-readable code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "app_error",
        status_code: int = 400,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details
        # Optional response headers (e.g. Retry-After for rate limiting).
        self.headers = headers
        super().__init__(message)


class NotFoundError(AppError):
    def __init__(self, message: str, *, code: str = "not_found", details: Any = None) -> None:
        super().__init__(message, code=code, status_code=404, details=details)


class ConflictError(AppError):
    def __init__(self, message: str, *, code: str = "conflict", details: Any = None) -> None:
        super().__init__(message, code=code, status_code=409, details=details)


class UnauthorizedError(AppError):
    def __init__(self, message: str, *, code: str = "unauthorized", details: Any = None) -> None:
        super().__init__(message, code=code, status_code=401, details=details)


class ForbiddenError(AppError):
    def __init__(self, message: str, *, code: str = "forbidden", details: Any = None) -> None:
        super().__init__(message, code=code, status_code=403, details=details)


class ValidationFailed(AppError):
    def __init__(self, message: str, *, code: str = "validation_error", details: Any = None) -> None:
        super().__init__(message, code=code, status_code=422, details=details)


class TooManyRequestsError(AppError):
    """The caller exceeded a rate limit (HTTP 429)."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "rate_limited",
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message, code=code, status_code=429, details=details, headers=headers
        )


def _error_body(code: str, message: str, details: Any = None) -> dict:
    body: dict = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return body


def _safe_validation_details(errors: list[dict]) -> list[dict]:
    """Keep field/type/message information without echoing submitted values."""

    allowed = ("type", "loc", "msg")
    return [
        {key: error[key] for key in allowed if key in error}
        for error in errors
    ]


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(exc.code, exc.message, exc.details),
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        messages = []
        for err in errors:
            msg = err.get("msg", "")
            if msg.startswith("Value error, "):
                msg = msg[len("Value error, ") :]
            loc = err.get("loc", ())
            field = str(loc[-1]) if loc and loc[-1] != "body" else ""
            if field and not msg.lower().startswith(field.lower()):
                messages.append(f"{field.replace('_', ' ').capitalize()}: {msg}")
            else:
                messages.append(msg)
        main_message = "; ".join(messages) if messages else "Request validation failed."
        return JSONResponse(
            status_code=422,
            content=_error_body(
                "validation_error",
                main_message,
                details=_safe_validation_details(errors),
            ),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        content = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body("http_error", content),
        )

    @app.exception_handler(DocumentEncryptionConfigError)
    async def document_encryption_config_error_handler(
        request: Request, exc: DocumentEncryptionConfigError
    ) -> JSONResponse:
        # A missing or malformed key ring is an operator problem; reporting it
        # as "could not be decrypted" sends people hunting for corrupt data.
        logger.error(
            "Document encryption is not configured (%s): set "
            "DOCUMENT_ENCRYPTION_KEYS and DOCUMENT_ENCRYPTION_ACTIVE_KEY_ID.",
            request.url.path,
        )
        return JSONResponse(
            status_code=503,
            content=_error_body(
                "document_encryption_unavailable",
                "Document storage is not available: the server's document "
                "encryption keys are not configured.",
            ),
        )

    @app.exception_handler(DocumentEncryptionError)
    async def document_encryption_error_handler(
        request: Request, exc: DocumentEncryptionError
    ) -> JSONResponse:
        logger.warning("Document decryption failed on %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content=_error_body(
                "document_decryption_failed",
                "Document content could not be decrypted.",
            ),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled exception on %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content=_error_body("internal_error", "An unexpected error occurred."),
        )


__all__ = [
    "AppError",
    "NotFoundError",
    "ConflictError",
    "UnauthorizedError",
    "ForbiddenError",
    "TooManyRequestsError",
    "ValidationFailed",
    "register_exception_handlers",
]