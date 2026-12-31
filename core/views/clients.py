from __future__ import annotations

from decimal import Decimal

from django.contrib import messages
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from ..forms import ClientForm
from ..models import Client, Commande
from .shared import is_htmx


def _client_orders(client):
    return list(
        Commande.objects.filter(client=client)
        .prefetch_related("lignes")
        .order_by("-date_depot")
    )


def _client_detail_context(client, edit_form=None, open_edit_modal=False):
    orders = _client_orders(client)
    total_paid = sum(
        (order.montant_paye for order in orders if not order.est_annule), Decimal("0.00")
    )
    outstanding = sum(
        (
            max(order.montant_total - order.montant_paye, Decimal("0.00"))
            for order in orders
            if not order.est_annule
        ),
        Decimal("0.00"),
    )
    return {
        "client": client,
        "orders": orders,
        "order_count": len(orders),
        "total_paid": total_paid,
        "outstanding": outstanding,
        "edit_form": edit_form or ClientForm(instance=client),
        "open_edit_modal": open_edit_modal,
    }


def clients_view(request):
    query = request.GET.get("q", "").strip()
    clients = Client.objects.all()
    if query:
        clients = clients.filter(
            Q(nom__icontains=query)
            | Q(telephone__icontains=query)
            | Q(email__icontains=query)
            | Q(numero_recu__icontains=query)
        )
    clients = list(clients[:100])
    context = {"clients": clients, "query": query}
    if is_htmx(request):
        return render(request, "clients/_list.html", context)
    context["create_form"] = ClientForm()
    context["open_create_modal"] = False
    return render(request, "clients/list.html", context)


def client_detail(request, pk):
    client = get_object_or_404(Client, pk=pk)
    return render(request, "clients/detail.html", _client_detail_context(client))


def client_create(request):
    if request.method != "POST":
        raise Http404
    form = ClientForm(request.POST)
    if form.is_valid():
        client = form.save()
        messages.success(request, "Client créé.")
        return redirect("client_detail", pk=client.pk)
    clients = list(Client.objects.all()[:100])
    return render(
        request,
        "clients/list.html",
        {
            "clients": clients,
            "query": "",
            "create_form": form,
            "open_create_modal": True,
        },
    )


def client_edit(request, pk):
    client = get_object_or_404(Client, pk=pk)
    if request.method != "POST":
        raise Http404
    form = ClientForm(request.POST, instance=client)
    if form.is_valid():
        form.save()
        messages.success(request, "Client mis à jour.")
        return redirect("client_detail", pk=client.pk)
    return render(
        request,
        "clients/detail.html",
        _client_detail_context(client, edit_form=form, open_edit_modal=True),
    )
