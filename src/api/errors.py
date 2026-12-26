"""Typed API errors and the stable error envelope (SPEC Sections 4.1 and 7).

Every rejection returns {"error": code, "details": [...]} with a stable
machine readable code; no stack traces or internals ever leak.
"""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from src.observability import get_logger

STABLE_ERROR_CODES: frozenset[str] = frozenset(
    {
        "validation_failed",
        "unknown_tenant",
        "bad_phone",
        "payload_too_large",
        "rate_limited",
        "unauthorized",
        "forbidden",
        "conflict_stale",
        "conflict_photo_required",
        "not_found_in_scope",
        "duplicate_collision",
        "provider_error",
        "internal_error",
    }
)

STATUS_BY_CODE: dict[str, int] = {
    "validation_failed": 400,
    "unknown_tenant": 400,
    "bad_phone": 400,
    "duplicate_collision": 400,
    "unauthorized": 401,
    "forbidden": 403,
    "not_found_in_scope": 404,
    "conflict_stale": 409,
    "conflict_photo_required": 409,
    "payload_too_large": 413,
    "rate_limited": 429,
    "provider_error": 502,
    "internal_error": 500,
}


class ApiError(Exception):
    """One stable API rejection, raised at the boundary that owns it."""

    def __init__(self, code: str, details: list[str] | None = None) -> None:
        """Validate the code against the stable set and store the details."""
        if code not in STABLE_ERROR_CODES:
            raise ValueError(f"unknown stable error code: {code}")
        super().__init__(code)
        self.code = code
        self.details = details or []

    @property
    def status_code(self) -> int:
        """The HTTP status for this stable code."""
        return STATUS_BY_CODE[self.code]


def error_response(code: str, details: list[str] | None = None) -> JSONResponse:
    """Render the stable error envelope (SPEC Section 7)."""
    error = ApiError(code, details)
    return JSONResponse(
        status_code=error.status_code,
        content={"error": error.code, "details": error.details},
    )


async def api_error_handler(request: Request, error: Exception) -> JSONResponse:
    """FastAPI handler for typed ApiError raises (Starlette's handler contract)."""
    _ = request
    if not isinstance(error, ApiError):
        raise error
    get_logger(__name__).warning(
        "api.request_rejected", error_code=error.code, detail_count=len(error.details)
    )
    return error_response(error.code, error.details)


def validation_details(error: RequestValidationError) -> list[str]:
    """Format FastAPI validation errors into stable detail strings."""
    details: list[str] = []
    for item in error.errors():
        location = ".".join(str(part) for part in item.get("loc", ()))
        message = str(item.get("msg", "invalid value"))
        details.append(f"field {location}: {message}" if location else message)
    return details


async def request_validation_error_handler(
    request: Request, error: Exception
) -> JSONResponse:
    """Return SPEC Section 7 validation_failed envelope with HTTP 400."""
    _ = request
    if not isinstance(error, RequestValidationError):
        raise error
    details = validation_details(error)
    response = error_response("validation_failed", details)
    get_logger(__name__).warning(
        "api.request_rejected",
        error_code="validation_failed",
        detail_count=len(details),
    )
    return response
