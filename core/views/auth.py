from django.contrib import messages
from django.conf import settings
from django.contrib.auth.views import (
    LoginView,
    LogoutView,
    PasswordChangeView,
)
from django.http import JsonResponse
from django.urls import reverse_lazy
from django.views.decorators.http import require_GET

from ..forms import AppLoginForm, StyledPasswordChangeForm


class AppLoginView(LoginView):
    template_name = "auth/login.html"
    authentication_form = AppLoginForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Django's authentication views inject a RequestSite "site_name"
        # (the host name). Keep the business name in the login shell.
        context["site_name"] = settings.SITE_NAME
        context["site_tagline"] = settings.SITE_TAGLINE
        return context


class AppLogoutView(LogoutView):
    next_page = "login"


class AppPasswordChangeView(PasswordChangeView):
    template_name = "auth/password_change.html"
    form_class = StyledPasswordChangeForm
    success_url = reverse_lazy("dashboard")

    def form_valid(self, form):
        messages.success(self.request, "Mot de passe mis à jour.")
        return super().form_valid(form)


@require_GET
def health(request):
    return JsonResponse({"status": "ok", "app": "LaundryMate"})
