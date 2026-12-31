from django.shortcuts import render

from ..services import dashboard_data


def dashboard(request):
    context = dashboard_data()
    return render(request, "dashboard.html", context)

