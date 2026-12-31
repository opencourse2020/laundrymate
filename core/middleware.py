from django.conf import settings
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import urlencode


class AppAccessMiddleware:
    """Protect the whole application with the staff session.

    Only the sign-in screen, public order tracking, static/media files and the
    Django admin are reachable without a session. The Django admin performs its
    own staff check.
    """

    PUBLIC_PREFIXES = (
        "/login",
        "/logout",
        "/suivi/",
        "/static/",
        "/media/",
        "/django-admin/",
        "/health/",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if path.startswith(self.PUBLIC_PREFIXES):
            return self.get_response(request)

        if not request.user.is_authenticated:
            login_url = reverse("login")
            return redirect(f"{login_url}?{urlencode({'next': request.get_full_path()})}")

        if not request.user.is_staff:
            return HttpResponseForbidden(
                render(
                    request,
                    "errors/403.html",
                    {"reason": "Ce compte n'a pas accès à l'application."},
                    status=403,
                ).content
            )

        return self.get_response(request)
