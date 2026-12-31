from __future__ import annotations

from decimal import Decimal

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from ..forms import CloseCashForm, ExpenseForm, OpenCashForm, ReceiptBookForm
from ..models import CaisseSession, Paiement, RecuCarnet
from ..services import (
    activate_receipt_book,
    add_expense,
    cash_session_summary,
    close_cash_session,
    create_receipt_book,
    get_open_cash_session,
    open_cash_session,
)
from .shared import first_error_message


def cash_index(request):
    tab = request.GET.get("tab", "caisse")
    if tab not in {"caisse", "carnets"}:
        tab = "caisse"
    active = (
        CaisseSession.objects.filter(statut=CaisseSession.Statut.OUVERTE)
        .prefetch_related("paiements__commande", "depenses")
        .first()
    )
    summary = cash_session_summary(active) if active else None
    method_rows = []
    if summary:
        for mode, label in Paiement.Mode.choices:
            method_rows.append(
                {"mode": mode, "label": label, "total": summary["by_mode"].get(mode, Decimal("0.00"))}
            )
    history = list(
        CaisseSession.objects.filter(statut=CaisseSession.Statut.CLOTUREE)
        .order_by("-date_cloture")[:12]
    )
    default_operator = (request.user.get_full_name() or request.user.get_username())[:120]
    carnets = list(RecuCarnet.objects.all())
    active_carnet = next((carnet for carnet in carnets if carnet.actif), None)
    context = {
        "tab": tab,
        "active": active,
        "summary": summary,
        "method_rows": method_rows,
        "history": history,
        "open_form": OpenCashForm(initial={"operateur": default_operator}),
        "expense_form": ExpenseForm(),
        "close_form": CloseCashForm(initial={"total_reel": summary["theoretical"] if summary else 0}),
        "receipt_form": ReceiptBookForm(),
        "carnets": carnets,
        "active_carnet": active_carnet,
    }
    return render(request, "cash/index.html", context)


def cash_open(request):
    if request.method != "POST":
        raise Http404
    form = OpenCashForm(request.POST)
    if form.is_valid():
        try:
            open_cash_session(
                form.cleaned_data["fond_caisse"],
                form.cleaned_data["operateur"],
                user=request.user,
            )
            messages.success(request, "Session de caisse ouverte.")
        except ValidationError as exc:
            messages.error(request, first_error_message(exc))
    else:
        messages.error(request, "Vérifiez le fond de caisse et l'opérateur.")
    return redirect("/cash/?tab=caisse")


def cash_expense(request):
    if request.method != "POST":
        raise Http404
    session = get_open_cash_session()
    if not session:
        messages.error(request, "Aucune session de caisse ouverte.")
        return redirect("/cash/?tab=caisse")
    form = ExpenseForm(request.POST)
    if form.is_valid():
        try:
            add_expense(
                session,
                form.cleaned_data["montant"],
                form.cleaned_data["motif"],
                user=request.user,
            )
            messages.success(request, "Dépense enregistrée.")
        except ValidationError as exc:
            messages.error(request, first_error_message(exc))
    else:
        messages.error(request, "Vérifiez le montant et le motif de la dépense.")
    return redirect("/cash/?tab=caisse")


def cash_close(request):
    if request.method != "POST":
        raise Http404
    session = get_open_cash_session()
    if not session:
        messages.error(request, "Aucune session de caisse ouverte.")
        return redirect("/cash/?tab=caisse")
    form = CloseCashForm(request.POST)
    if form.is_valid():
        try:
            close_cash_session(session, form.cleaned_data["total_reel"], user=request.user)
            messages.success(request, "Session de caisse clôturée.")
        except ValidationError as exc:
            messages.error(request, first_error_message(exc))
    else:
        messages.error(request, "Saisissez le total réel en caisse.")
    return redirect("/cash/?tab=caisse")


def receipt_create(request):
    if request.method != "POST":
        raise Http404
    form = ReceiptBookForm(request.POST)
    if form.is_valid():
        try:
            create_receipt_book(form.cleaned_data["debut"])
            messages.success(request, "Carnet de reçus créé et activé.")
        except ValidationError as exc:
            messages.error(request, first_error_message(exc))
    else:
        messages.error(request, "Numéro de début invalide.")
    return redirect("/cash/?tab=carnets")


def receipt_activate(request, pk):
    if request.method != "POST":
        raise Http404
    carnet = get_object_or_404(RecuCarnet, pk=pk)
    try:
        activate_receipt_book(carnet)
        messages.success(request, f"Carnet {carnet.debut:04d}–{carnet.fin:04d} activé.")
    except ValidationError as exc:
        messages.error(request, first_error_message(exc))
    return redirect("/cash/?tab=carnets")

