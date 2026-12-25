"""OTLP endpoint and header configuration helpers (SPEC Section 15.5, ED-36).

OTEL_EXPORTER_OTLP_ENDPOINT is the base OTLP endpoint; traces and logs use
the standard signal paths. OTEL_EXPORTER_OTLP_HEADERS carries the optional
write token header (for example the Logfire Authorization bearer token) and
is a secret setting read only through Settings (ED-24).
"""

from src.config import Settings

OTLP_HEADERS_SEPARATOR: str = ","
OTLP_HEADER_ASSIGNMENT: str = "="
OTLP_TRACES_PATH: str = "v1/traces"
OTLP_LOGS_PATH: str = "v1/logs"
OTEL_EXPORT_TIMEOUT_S: float = 5.0
"""Bound on every OTLP export request (U-05 external timeout rule)."""


def parse_otlp_headers(settings: Settings) -> dict[str, str]:
    """Parse the configured key=value header list into a plain mapping."""
    raw_headers = settings.otel_exporter_otlp_headers.get_secret_value()
    if not raw_headers.strip():
        return {}
    headers: dict[str, str] = {}
    for entry in raw_headers.split(OTLP_HEADERS_SEPARATOR):
        if not entry.strip():
            continue
        if OTLP_HEADER_ASSIGNMENT not in entry:
            raise ValueError(
                "OTEL_EXPORTER_OTLP_HEADERS entries must use key=value form"
            )
        name, value = entry.split(OTLP_HEADER_ASSIGNMENT, 1)
        name = name.strip()
        if not name:
            raise ValueError(
                "OTEL_EXPORTER_OTLP_HEADERS entries need a non empty header name"
            )
        headers[name] = value.strip()
    return headers


def otlp_signal_endpoint(base_endpoint: str, signal_path: str) -> str:
    """Resolve the signal specific URL from the configured base endpoint."""
    return f"{base_endpoint.rstrip('/')}/{signal_path}"
