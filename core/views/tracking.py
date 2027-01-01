from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import urlencode

from ..models import Commande


def tracking(request, tracking_uuid):
    order = get_object_or_404(
        Commande.objects.select_related("client").prefetch_related(
            "lignes__article", "lignes__prestation"
        ),
        tracking_uuid=tracking_uuid,
    )
    if request.user.is_authenticated and request.user.is_staff:
        return redirect(f"{reverse('pickup')}?order={order.pk}")
    if order.est_annule:
        current_step = -1
    elif order.est_retire:
        current_step = 3
    else:
        current_step = {
            Commande.Statut.RECU: 0,
            Commande.Statut.PRODUCTION: 1,
            Commande.Statut.PARTIEL: 2,
            Commande.Statut.PRET: 2,
        }.get(order.statut, 0)
    steps = [
        {"key": "recu", "label": "Reçu", "icon": "bi-inbox"},
        {"key": "production", "label": "En production", "icon": "bi-droplet-half"},
        {"key": "pret", "label": "Prêt", "icon": "bi-bag-check"},
        {"key": "retire", "label": "Retiré", "icon": "bi-check2-circle"},
    ]
    for index, step in enumerate(steps):
        step["done"] = index <= current_step
        step["current"] = index == current_step
    next_url = f"{reverse('pickup')}?{urlencode({'order': order.pk})}"
    return render(
        request,
        "tracking/detail.html",
        {
            "order": order,
            "steps": steps,
            "current_step": current_step,
            "next_url": next_url,
        },
    )
