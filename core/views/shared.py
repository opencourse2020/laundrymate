from __future__ import annotations

from django.core.exceptions import ValidationError
from django.http import HttpResponse


def is_htmx(request) -> bool:
    return request.headers.get("HX-Request") == "true"


def htmx_redirect(url: str) -> HttpResponse:
    response = HttpResponse(status=204)
    response["HX-Redirect"] = url
    return response


def first_error_message(error: ValidationError, default: str = "Une erreur est survenue.") -> str:
    if hasattr(error, "messages") and error.messages:
        return error.messages[0]
    return default


def display_number_from_query(query: str) -> int | None:
    """Parse a 1-4 digit display number such as 0042 or #42."""
    value = (query or "").strip().lstrip("#")
    if value.isdigit() and len(value) <= 4:
        return int(value)
    return None

