from __future__ import annotations

from datetime import datetime
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from ..forms import CheckoutForm, QuickClientForm
from ..constants import STANDARD_COLORS
from ..models import (
    Article,
    ArticleOption,
    Client,
    Commande,
    CouleurPersonnalisee,
    Paiement,
    Prestation,
    Tarif,
)
from ..pos import (
    POS_CART_KEY,
    POS_REMISE_KEY,
    add_to_cart,
    build_pos_context,
    cart_context,
    clear_pos_session,
    clear_selected_client,
    client_search_results,
    get_cart,
    get_selected_client,
    save_cart,
    set_remise,
    set_selected_client,
)
from ..services import create_order, create_passage_client, pickup_order
from .shared import first_error_message, htmx_redirect, is_htmx


def _client_panel(request, client=None, include_oob=False):
    if include_oob:
        context = cart_context(request.session)
        context["oob_checkout"] = True
        return render(request, "pos/partials/client_panel.html", context)
    return render(request, "pos/partials/client_panel.html", {"client": client})


def _cart_response(request, error: str | None = None):
    context = cart_context(request.session)
    context["cart_error"] = error
    return render(request, "pos/partials/cart_panel.html", context)


def pos_deposit(request):
    done_order = None
    done = request.GET.get("done")
    if done:
        done_order = (
            Commande.objects.select_related("client")
            .prefetch_related("lignes__article", "lignes__prestation", "lignes__article_option")
            .filter(tracking_uuid=done)
            .first()
        )
    context = build_pos_context(request, done_order=done_order)
    return render(request, "pos/deposit.html", context)


def pos_client_search(request):
    query = request.GET.get("q", "").strip()
    return render(
        request,
        "pos/partials/client_results.html",
        {
            "clients": client_search_results(query),
            "query": query,
        },
    )


def pos_client_select(request, client_id):
    if request.method != "POST":
        raise Http404
    client = Client.objects.filter(pk=client_id).first()
    if not client:
        return _client_panel(request, None)
    set_selected_client(request.session, client)
    return _client_panel(request, client, include_oob=True)


def pos_client_clear(request):
    if request.method != "POST":
        raise Http404
    clear_selected_client(request.session)
    return _client_panel(request, None, include_oob=True)


def pos_client_walkin(request):
    if request.method != "POST":
        raise Http404
    client = create_passage_client(user=request.user)
    set_selected_client(request.session, client)
    return _client_panel(request, client, include_oob=True)


def pos_client_create(request):
    if request.method != "POST":
        raise Http404
    form = QuickClientForm(request.POST)
    if form.is_valid():
        client = form.save()
        set_selected_client(request.session, client)
        messages.success(request, "Client créé et sélectionné.")
    else:
        messages.error(request, "Vérifiez les informations du client.")
    return redirect("pos")


def pos_cart_add(request):
    if request.method != "POST":
        raise Http404
    article = Article.objects.filter(pk=request.POST.get("article_id")).first()
    prestation = Prestation.objects.filter(pk=request.POST.get("prestation_id")).first()
    if not article or not prestation:
        return _cart_response(request, "Article ou prestation introuvable.")
    try:
        add_to_cart(request.session, article, prestation)
    except ValidationError as exc:
        return _cart_response(request, first_error_message(exc))
    return _cart_response(request)


def pos_cart_clear(request):
    if request.method != "POST":
        raise Http404
    save_cart(request.session, [])
    request.session.pop(POS_REMISE_KEY, None)
    return _cart_response(request)


def pos_line_update(request, key):
    if request.method != "POST":
        raise Http404
    cart = get_cart(request.session)
    line = next((item for item in cart if item.get("key") == key), None)
    if line is None:
        return _cart_response(request, "L'article n'est plus dans le panier.")
    field = request.POST.get("field", "")
    error = None
    if field == "quantity":
        try:
            quantity = int(request.POST.get("quantite", 1))
        except (TypeError, ValueError):
            quantity = 1
        if quantity < 1:
            quantity = 1
        if quantity > 999:
            quantity = 999
        line["quantite"] = quantity
        line["couleurs"] = list(line.get("couleurs", []))[:quantity]
    elif field == "service":
        prestation = Prestation.objects.filter(pk=request.POST.get("prestation_id")).first()
        if not prestation:
            error = "Prestation introuvable."
        elif not Article.objects.filter(pk=line["article_id"]).exists():
            error = "Article introuvable."
        else:
            if not Tarif.objects.filter(
                article_id=line["article_id"], prestation_id=prestation.pk
            ).exists():
                error = f"Aucun tarif pour cet article — {prestation.nom}."
            else:
                line["prestation_id"] = prestation.pk
    elif field == "details":
        option_id = request.POST.get("option_id") or None
        if option_id:
            try:
                option = ArticleOption.objects.get(pk=option_id, article_id=line["article_id"])
                line["option_id"] = option.pk
            except ArticleOption.DoesNotExist:
                error = "Option invalide pour cet article."
        else:
            line["option_id"] = None
        if not error:
            valid_colors = {item["nom"] for item in STANDARD_COLORS} | set(
                CouleurPersonnalisee.objects.values_list("nom", flat=True)
            )
            colors = []
            for color in request.POST.getlist("couleurs"):
                if color in valid_colors and color not in colors:
                    colors.append(color)
            line["couleurs"] = colors[: int(line.get("quantite", 1))]
            line["reserves"] = request.POST.get("reserves", "").strip()[:255]
    else:
        error = "Modification inconnue."

    if not error:
        save_cart(request.session, cart)
    return _cart_response(request, error)


def pos_line_remove(request, key):
    if request.method != "POST":
        raise Http404
    cart = [line for line in get_cart(request.session) if line.get("key") != key]
    save_cart(request.session, cart)
    if not cart:
        request.session.pop(POS_REMISE_KEY, None)
    return _cart_response(request)


def pos_cart_discount(request):
    if request.method != "POST":
        raise Http404
    raw = (request.POST.get("remise") or "0").strip().replace(",", ".")
    try:
        value = Decimal(raw or "0")
    except (InvalidOperation, ValueError):
        return _cart_response(request, "Remise invalide.")
    if value < 0:
        return _cart_response(request, "La remise ne peut pas être négative.")
    subtotal = cart_context(request.session)["subtotal"]
    if value > subtotal:
        value = subtotal
    set_remise(request.session, value)
    return _cart_response(request)


def pos_checkout(request):
    if request.method != "POST":
        raise Http404
    form = CheckoutForm(request.POST)
    if not form.is_valid():
        context = build_pos_context(
            request,
            form=form,
            error="Vérifiez les informations du dépôt.",
            open_checkout_modal=True,
        )
        return render(request, "pos/deposit.html", context)

    cart = cart_context(request.session)
    client = cart["client"]
    if not client:
        context = build_pos_context(
            request,
            form=form,
            error="Sélectionnez un client avant de valider le dépôt.",
            open_checkout_modal=True,
        )
        return render(request, "pos/deposit.html", context)

    retrait_date = form.cleaned_data["retrait_date"]
    if retrait_date < timezone.localdate():
        context = build_pos_context(
            request,
            form=form,
            error="La date de retrait ne peut pas être dans le passé.",
            open_checkout_modal=True,
        )
        return render(request, "pos/deposit.html", context)

    pickup_at = datetime.combine(retrait_date, form.cleaned_data["retrait_heure"])
    pickup_at = timezone.make_aware(pickup_at, timezone.get_current_timezone())

    try:
        order = create_order(
            client=client,
            cart_lines=get_cart(request.session),
            date_retrait_prevue=pickup_at,
            urgence=form.cleaned_data["urgence"],
            notes=form.cleaned_data["notes"],
            remise=form.cleaned_data.get("remise") or Decimal("0.00"),
            payment_amount=form.cleaned_data.get("payment_amount") or Decimal("0.00"),
            payment_mode=form.cleaned_data.get("payment_mode") or Paiement.Mode.ESPECES,
            user=request.user,
        )
    except ValidationError as exc:
        context = build_pos_context(
            request,
            form=form,
            error=first_error_message(exc),
            open_checkout_modal=True,
        )
        return render(request, "pos/deposit.html", context)

    clear_pos_session(request.session)
    messages.success(request, f"Dépôt {order.numero} enregistré.")
    return redirect(f"{reverse('pos')}?done={order.tracking_uuid}")


def _pickup_search(query: str):
    base = (
        Commande.objects.select_related("client")
        .exclude(statut__in=[Commande.Statut.RETIRE, Commande.Statut.ANNULE])
    )
    if query:
        qs = base.filter(
            Q(numero__icontains=query)
            | Q(client__nom__icontains=query)
            | Q(client__telephone__icontains=query)
            | Q(client__numero_recu__icontains=query)
        ).order_by("-urgence", "date_retrait_prevue")
        title = "Résultats"
    else:
        qs = base.filter(statut=Commande.Statut.PRET).order_by("-urgence", "date_retrait_prevue")
        title = "Prêtes au retrait"
    return list(qs[:20]), title


def _pickup_detail_context(order, error=None):
    return {
        "order": order,
        "error": error,
        "remaining": order.reste_a_payer,
        "mode_choices": Paiement.Mode.choices,
    }


def pickup_view(request):
    query = request.GET.get("q", "").strip()
    results, result_title = _pickup_search(query)
    selected_order = None
    order_ref = request.GET.get("order")
    if order_ref:
        selected_order = (
            Commande.objects.select_related("client")
            .prefetch_related("lignes__article", "lignes__prestation", "paiements")
            .filter(pk=order_ref)
            .first()
        )
    done_order = None
    done = request.GET.get("done")
    if done:
        done_order = (
            Commande.objects.select_related("client")
            .prefetch_related("lignes__article", "lignes__prestation", "lignes__article_option")
            .filter(tracking_uuid=done)
            .first()
        )
    return render(
        request,
        "pos/pickup.html",
        {
            "results": results,
            "result_title": result_title,
            "query": query,
            "selected_order": selected_order,
            "done_order": done_order,
            "mode_choices": Paiement.Mode.choices,
        },
    )


def pickup_results(request):
    query = request.GET.get("q", "").strip()
    results, result_title = _pickup_search(query)
    return render(
        request,
        "pos/partials/pickup_results.html",
        {"results": results, "result_title": result_title, "query": query},
    )


def pickup_detail(request, pk):
    order = get_object_or_404(
        Commande.objects.select_related("client").prefetch_related("lignes__article", "lignes__prestation", "paiements"),
        pk=pk,
    )
    return render(request, "pos/partials/pickup_detail.html", _pickup_detail_context(order))


def pickup_confirm(request, pk):
    if request.method != "POST":
        raise Http404
    order = get_object_or_404(
        Commande.objects.select_related("client").prefetch_related("lignes__article", "lignes__prestation"),
        pk=pk,
    )
    mode = request.POST.get("mode") or None
    try:
        order = pickup_order(order, mode=mode, user=request.user)
    except ValidationError as exc:
        order = get_object_or_404(
            Commande.objects.select_related("client").prefetch_related("lignes__article", "lignes__prestation"),
            pk=pk,
        )
        context = _pickup_detail_context(order, first_error_message(exc))
        if is_htmx(request):
            return render(request, "pos/partials/pickup_detail.html", context)
        return render(
            request,
            "pos/pickup.html",
            {
                "results": _pickup_search("")[0],
                "result_title": "Prêtes au retrait",
                "query": "",
                "selected_order": order,
                "done_order": None,
                "mode_choices": Paiement.Mode.choices,
                "error": context["error"],
            },
        )
    messages.success(request, f"Commande {order.numero} retirée.")
    url = f"{reverse('pickup')}?done={order.tracking_uuid}"
    if is_htmx(request):
        return htmx_redirect(url)
    return redirect(url)
