from __future__ import annotations

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from ..forms import AdjustmentForm, PaymentForm
from ..models import Commande, CommandeLigne, Paiement
from ..services import (
    advance_line,
    apply_pickup_adjustment,
    cancel_order,
    mark_order_ready,
    record_payment,
)
from .shared import display_number_from_query, first_error_message, is_htmx


def _order_queryset():
    return (
        Commande.objects.select_related("client")
        .prefetch_related(
            "lignes__article",
            "lignes__prestation",
            "lignes__article_option",
            "paiements",
            "ajustements_retrait",
        )
    )


def _order_detail_context(
    order, payment_form=None, adjustment_form=None, feedback=None, error=None
):
    if payment_form is None and order.reste_a_payer > 0 and not order.est_annule:
        payment_form = PaymentForm(
            initial={"amount": order.reste_a_payer, "mode": Paiement.Mode.ESPECES}
        )
    if adjustment_form is None:
        adjustment_form = AdjustmentForm()
    return {
        "order": order,
        "remaining": order.reste_a_payer,
        "payment_form": payment_form,
        "adjustment_form": adjustment_form,
        "feedback": feedback,
        "error": error,
    }


def orders_view(request):
    query = request.GET.get("q", "").strip()
    statut = request.GET.get("statut", "").strip()
    retard = request.GET.get("retard") == "1"
    qs = Commande.objects.select_related("client").order_by("-date_depot")
    if query:
        lookup = (
            Q(numero__icontains=query)
            | Q(client__nom__icontains=query)
            | Q(client__telephone__icontains=query)
            | Q(client__numero_recu__icontains=query)
        )
        display_number = display_number_from_query(query)
        if display_number is not None:
            lookup |= Q(affichage=display_number)
        qs = qs.filter(lookup)
    valid_statuses = {choice for choice, _ in Commande.Statut.choices}
    if statut in valid_statuses:
        qs = qs.filter(statut=statut)
    else:
        statut = ""
    if retard:
        qs = qs.filter(date_retrait_prevue__lt=timezone.now()).exclude(
            statut__in=[Commande.Statut.PRET, Commande.Statut.RETIRE, Commande.Statut.ANNULE]
        )
    orders = list(qs[:200])
    context = {
        "orders": orders,
        "query": query,
        "statut": statut,
        "retard": retard,
        "statuts": Commande.Statut.choices,
        "result_count": len(orders),
    }
    if is_htmx(request):
        return render(request, "orders/_list.html", context)
    return render(request, "orders/list.html", context)


def order_detail(request, pk):
    order = get_object_or_404(_order_queryset(), pk=pk)
    return render(request, "orders/detail.html", _order_detail_context(order))


def _order_action_response(
    request, pk, *, feedback=None, error=None, payment_form=None, adjustment_form=None
):
    order = get_object_or_404(_order_queryset(), pk=pk)
    context = _order_detail_context(
        order,
        payment_form=payment_form,
        adjustment_form=adjustment_form,
        feedback=feedback,
        error=error,
    )
    if is_htmx(request):
        return render(request, "orders/_detail.html", context)
    return redirect("order_detail", pk=pk)


def order_advance_line(request, pk, line_id):
    if request.method != "POST":
        raise Http404
    line = get_object_or_404(CommandeLigne, pk=line_id, commande_id=pk)
    try:
        advance_line(line.pk, user=request.user)
        feedback = "Production mise à jour."
        error = None
    except ValidationError as exc:
        feedback = None
        error = first_error_message(exc)
    if not is_htmx(request):
        if error:
            messages.error(request, error)
        else:
            messages.success(request, feedback)
        return redirect("order_detail", pk=pk)
    return _order_action_response(request, pk, feedback=feedback, error=error)


def order_mark_ready(request, pk):
    if request.method != "POST":
        raise Http404
    order = get_object_or_404(Commande, pk=pk)
    try:
        mark_order_ready(order, user=request.user)
        feedback, error = "Tous les articles sont prêts.", None
    except ValidationError as exc:
        feedback, error = None, first_error_message(exc)
    if not is_htmx(request):
        if error:
            messages.error(request, error)
        else:
            messages.success(request, feedback)
        return redirect("order_detail", pk=pk)
    return _order_action_response(request, pk, feedback=feedback, error=error)


def order_cancel(request, pk):
    if request.method != "POST":
        raise Http404
    order = get_object_or_404(Commande, pk=pk)
    try:
        cancel_order(order, user=request.user)
        feedback, error = "Commande annulée.", None
    except ValidationError as exc:
        feedback, error = None, first_error_message(exc)
    if not is_htmx(request):
        if error:
            messages.error(request, error)
        else:
            messages.success(request, feedback)
        return redirect("order_detail", pk=pk)
    return _order_action_response(request, pk, feedback=feedback, error=error)


def order_add_payment(request, pk):
    if request.method != "POST":
        raise Http404
    order = get_object_or_404(Commande, pk=pk)
    form = PaymentForm(request.POST)
    if not form.is_valid():
        return _order_action_response(
            request,
            pk,
            error="Vérifiez le montant et le mode de paiement.",
            payment_form=form,
        )
    try:
        record_payment(
            order,
            form.cleaned_data["amount"],
            form.cleaned_data["mode"],
            user=request.user,
        )
        feedback, error = "Paiement enregistré.", None
    except ValidationError as exc:
        feedback, error = None, first_error_message(exc)
    if not is_htmx(request):
        if error:
            messages.error(request, error)
        else:
            messages.success(request, feedback)
        return redirect("order_detail", pk=pk)
    return _order_action_response(
        request, pk, feedback=feedback, error=error, payment_form=form if error else None
    )


def order_add_adjustment(request, pk):
    if request.method != "POST":
        raise Http404
    order = get_object_or_404(Commande, pk=pk)
    form = AdjustmentForm(request.POST)
    if not form.is_valid():
        return _order_action_response(
            request,
            pk,
            error="Vérifiez le montant de la remise.",
            adjustment_form=form,
        )
    try:
        apply_pickup_adjustment(
            order, form.cleaned_data["montant"], user=request.user
        )
        feedback, error = "Ajustement au retrait enregistré.", None
    except ValidationError as exc:
        feedback, error = None, first_error_message(exc)
    if not is_htmx(request):
        if error:
            messages.error(request, error)
        else:
            messages.success(request, feedback)
        return redirect("order_detail", pk=pk)
    return _order_action_response(
        request,
        pk,
        feedback=feedback,
        error=error,
        adjustment_form=form if error else None,
    )
