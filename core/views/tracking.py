from django.shortcuts import get_object_or_404, render

from ..models import Commande


def tracking(request, tracking_uuid):
    order = get_object_or_404(
        Commande.objects.select_related("client").prefetch_related(
            "lignes__article", "lignes__prestation"
        ),
        tracking_uuid=tracking_uuid,
    )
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
    return render(
        request,
        "tracking/detail.html",
        {
            "order": order,
            "steps": steps,
            "current_step": current_step,
        },
    )

