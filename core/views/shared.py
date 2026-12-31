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


