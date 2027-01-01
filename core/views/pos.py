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

from ..forms import CheckoutForm, PickupPaymentForm, QuickClientForm
from ..constants import GENRE_IMAGE_FILES, STANDARD_COLORS
from ..models import (
    Article,
    ArticleOption,
    Client,
    Commande,
    CommandeLigne,
    CouleurPersonnalisee,
    Paiement,
    Prestation,
    Remise,
    Tarif,
)
from ..pos import (
    POS_EXTRA_REMISE_KEY,
    POS_REMISE_ID_KEY,
    add_configured_line,
    add_to_cart,
    build_pos_context,
    cart_context,
    clear_pos_session,
    clear_selected_client,
    client_search_results,
    get_cart,
    get_selected_client,
    save_cart,
    set_extra_remise,
    set_selected_remise,
    set_selected_client,
)
from ..services import create_order, create_passage_client, pickup_order
from .shared import (
    display_number_from_query,
    first_error_message,
    htmx_redirect,
    is_htmx,
)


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


def _valid_color_names() -> set[str]:
    return {item["nom"] for item in STANDARD_COLORS} | set(
        CouleurPersonnalisee.objects.values_list("nom", flat=True)
    )


def _article_modal_context(
    article,
    *,
    prestation_id=None,
    option_id=None,
    quantity=1,
    colors=None,
    genre=None,
    error=None,
):
    prestations = list(Prestation.objects.all())
    tarif_map = {
        tarif.prestation_id: tarif.prix
        for tarif in Tarif.objects.filter(article=article)
    }
    options = list(article.options.all())

    selected_service_id = None
    if prestation_id not in (None, ""):
        try:
            requested = int(prestation_id)
        except (TypeError, ValueError):
            requested = None
        if requested in tarif_map:
            selected_service_id = requested
    if selected_service_id is None and tarif_map:
        selected_service_id = next(
            (prestation.pk for prestation in prestations if prestation.pk in tarif_map),
            None,
        )
        for prestation in prestations:
            if prestation.nom == "Nettoyage à sec" and prestation.pk in tarif_map:
                selected_service_id = prestation.pk
                break

    selected_option_id = None
    if option_id not in (None, ""):
        try:
            requested_option = int(option_id)
        except (TypeError, ValueError):
            requested_option = None
        if any(option.pk == requested_option for option in options):
            selected_option_id = requested_option

    try:
        quantity = int(quantity)
    except (TypeError, ValueError):
        quantity = 1
    quantity = max(1, min(999, quantity))

    selected_colors = list(
        dict.fromkeys(str(color).strip() for color in (colors or []) if str(color).strip())
    )
    valid_colors = _valid_color_names()
    selected_colors = [color for color in selected_colors if color in valid_colors]
    custom_colors = list(CouleurPersonnalisee.objects.all())
    custom_color_names = {color.nom for color in custom_colors}
    selected_custom_colors = [
        color for color in selected_colors if color in custom_color_names
    ]

    genre_values = {value for value, _label in CommandeLigne.Genre.choices}
    selected_genre = str(genre or "").strip()
    if selected_genre not in genre_values:
        selected_genre = ""

    return {
        "article": article,
        "options": options,
        "services": [
            {
                "prestation": prestation,
                "has_tariff": prestation.pk in tarif_map,
                "price": tarif_map.get(prestation.pk),
            }
            for prestation in prestations
        ],
        "selected_service_id": selected_service_id,
        "selected_option_id": selected_option_id,
        "quantity": quantity,
        "standard_colors": STANDARD_COLORS,
        "custom_colors": custom_colors,
        "selected_colors": selected_colors,
        "selected_custom_colors": selected_custom_colors,
        "genre_choices": [
            {
                "value": value,
                "label": label,
                "image": GENRE_IMAGE_FILES.get(value, ""),
            }
            for value, label in CommandeLigne.Genre.choices
        ],
        "selected_genre": selected_genre,
        "can_add": bool(tarif_map),
        "error": error,
    }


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


def pos_article_choose(request, article_id):
    if request.method != "GET":
        raise Http404
    article = get_object_or_404(Article.objects.prefetch_related("options"), pk=article_id)
    return render(
        request,
        "pos/partials/article_modal.html",
        _article_modal_context(article, prestation_id=request.GET.get("prestation_id")),
    )


def pos_article_add(request):
    if request.method != "POST":
        raise Http404
    article = get_object_or_404(
        Article.objects.prefetch_related("options"),
        pk=request.POST.get("article_id"),
    )
    error = None
    quantity = 1
    raw_quantity = request.POST.get("quantite")
    try:
        quantity = int(raw_quantity or 1)
        if quantity < 1 or quantity > 999:
            raise ValueError
    except (TypeError, ValueError):
        quantity = 1
        error = "La quantité doit être comprise entre 1 et 999."

    prestation_id = request.POST.get("prestation_id")
    prestation = Prestation.objects.filter(pk=prestation_id).first() if prestation_id else None
    option_id = request.POST.get("option_id") or None
    option = None
    if option_id:
        option = ArticleOption.objects.filter(pk=option_id, article=article).first()
        if option is None:
            error = error or "Option invalide pour cet article."

    colors = list(
        dict.fromkeys(
            color.strip()
            for color in request.POST.getlist("couleurs")
            if color.strip()
        )
    )
    valid_colors = _valid_color_names()
    if any(color not in valid_colors for color in colors):
        error = error or "Une des couleurs sélectionnées est invalide."
    if len(colors) > quantity:
        error = error or "Sélectionnez au maximum une couleur par article."
    genre = (request.POST.get("genre") or "").strip()
    valid_genres = {value for value, _label in CommandeLigne.Genre.choices}
    if not genre:
        error = error or "Choisissez Homme, Femme, Garçon ou Fille."
    elif genre not in valid_genres:
        error = error or "Genre / âge invalide."

    if prestation is None:
        error = error or "Choisissez une prestation."
    elif not Tarif.objects.filter(article=article, prestation=prestation).exists():
        error = error or f"Aucun tarif défini pour {article.nom} — {prestation.nom}."

    if error is None:
        try:
            add_configured_line(
                request.session,
                article,
                prestation,
                quantity=quantity,
                option=option,
                colors=colors,
                genre=genre,
            )
        except ValidationError as exc:
            error = first_error_message(exc)

    if error:
        response = render(
            request,
            "pos/partials/article_modal.html",
            _article_modal_context(
                article,
                prestation_id=prestation_id,
                option_id=option_id,
                quantity=quantity,
                colors=colors,
                genre=genre,
                error=error,
            ),
        )
        response["HX-Retarget"] = "#article-modal-content"
        response["HX-Reswap"] = "innerHTML"
        return response

    response = _cart_response(request)
    response["HX-Trigger"] = "articleAdded"
    return response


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
    request.session.pop(POS_EXTRA_REMISE_KEY, None)
    request.session.pop(POS_REMISE_ID_KEY, None)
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
            if "genre" in request.POST:
                genre = (request.POST.get("genre") or "").strip()
                if genre and genre not in {
                    value for value, _label in CommandeLigne.Genre.choices
                }:
                    error = "Genre / âge invalide."
                else:
                    line["genre"] = genre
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
        request.session.pop(POS_EXTRA_REMISE_KEY, None)
        request.session.pop(POS_REMISE_ID_KEY, None)
    return _cart_response(request)


def pos_cart_discount(request):
    if request.method != "POST":
        raise Http404
    raw = (request.POST.get("extra_remise") or "0").strip().replace(",", ".")
    try:
        value = Decimal(raw or "0")
    except (InvalidOperation, ValueError):
        return _cart_response(request, "Extra-Remise invalide.")
    if value < 0:
        return _cart_response(request, "L'extra-remise ne peut pas être négative.")
    subtotal = cart_context(request.session)["remise_base"]
    if value > subtotal:
        value = subtotal
    set_extra_remise(request.session, value)
    return _cart_response(request)


def pos_cart_remise(request):
    if request.method != "POST":
        raise Http404
    remise_id = (request.POST.get("remise_id") or "").strip()
    if remise_id:
        remise = Remise.objects.filter(pk=remise_id).first()
        if remise is None:
            return _cart_response(request, "Remise introuvable.")
        set_selected_remise(request.session, remise)
    else:
        set_selected_remise(request.session, None)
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
            remise=cart["remise"],
            extra_remise=form.cleaned_data.get("extra_remise") or Decimal("0.00"),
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
        lookup = (
            Q(numero__icontains=query)
            | Q(client__nom__icontains=query)
            | Q(client__telephone__icontains=query)
            | Q(client__numero_recu__icontains=query)
        )
        display_number = display_number_from_query(query)
        if display_number is not None:
            lookup |= Q(affichage=display_number)
        qs = base.filter(lookup).order_by("-urgence", "date_retrait_prevue")
        title = "Résultats"
    else:
        qs = (
            base.filter(lignes__statut=CommandeLigne.Statut.PRET)
            .distinct()
            .order_by("-urgence", "date_retrait_prevue")
        )
        title = "Prêtes au retrait"
    return list(qs[:20]), title


def _pickup_detail_context(order, error=None, pickup_form=None, selected_line_ids=None):
    if pickup_form is None:
        pickup_form = PickupPaymentForm(
            initial={
                "payment_amount": order.reste_a_payer,
                "mode": Paiement.Mode.ESPECES,
            }
        )
    ready_lines = [
        line
        for line in order.lignes.all()
        if line.statut == CommandeLigne.Statut.PRET
    ]
    if selected_line_ids is None:
        selected_line_ids = [line.pk for line in ready_lines]
    else:
        normalized = set()
        for value in selected_line_ids:
            try:
                normalized.add(int(value))
            except (TypeError, ValueError):
                continue
        selected_line_ids = normalized
    return {
        "order": order,
        "error": error,
        "remaining": order.reste_a_payer,
        "pickup_form": pickup_form,
        "selected_line_ids": selected_line_ids,
        "ready_count": len(ready_lines),
        "client_est_passage": order.client.is_passage,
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
            .prefetch_related(
                "lignes__article",
                "lignes__prestation",
                "lignes__article_option",
                "paiements",
                "ajustements_retrait",
            )
            .filter(pk=order_ref)
            .first()
        )
    selected_pickup_context = (
        _pickup_detail_context(selected_order) if selected_order else None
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
            "selected_pickup_context": selected_pickup_context,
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
        Commande.objects.select_related("client").prefetch_related(
            "lignes__article",
            "lignes__prestation",
            "lignes__article_option",
            "paiements",
            "ajustements_retrait",
        ),
        pk=pk,
    )
    return render(request, "pos/partials/pickup_detail.html", _pickup_detail_context(order))


def pickup_confirm(request, pk):
    if request.method != "POST":
        raise Http404
    order = get_object_or_404(
        Commande.objects.select_related("client").prefetch_related(
            "lignes__article", "lignes__prestation", "lignes__article_option"
        ),
        pk=pk,
    )
    data = request.POST.copy()
    if "payment_amount" not in data:
        data["payment_amount"] = str(order.reste_a_payer)
    pickup_form = PickupPaymentForm(data)
    if not pickup_form.is_valid():
        selected_ids = (
            request.POST.getlist("line_ids")
            if request.POST.get("selection_submitted")
            else None
        )
        context = _pickup_detail_context(
            order,
            error="Vérifiez le montant et le mode de paiement.",
            pickup_form=pickup_form,
            selected_line_ids=selected_ids,
        )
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
                "selected_pickup_context": context,
                "done_order": None,
                "mode_choices": Paiement.Mode.choices,
                "error": context["error"],
            },
        )
    line_ids = request.POST.getlist("line_ids") if request.POST.get("selection_submitted") else None
    mode = pickup_form.cleaned_data.get("mode") or None
    try:
        order = pickup_order(
            order,
            mode=mode,
            user=request.user,
            line_ids=line_ids,
            payment_amount=pickup_form.cleaned_data.get("payment_amount"),
        )
    except ValidationError as exc:
        order = get_object_or_404(
            Commande.objects.select_related("client").prefetch_related(
                "lignes__article", "lignes__prestation", "lignes__article_option"
            ),
            pk=pk,
        )
        context = _pickup_detail_context(
            order,
            first_error_message(exc),
            pickup_form=pickup_form,
            selected_line_ids=line_ids,
        )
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
                "selected_pickup_context": context,
                "done_order": None,
                "mode_choices": Paiement.Mode.choices,
                "error": context["error"],
            },
        )
    if order.est_partiel:
        messages.success(request, f"Retrait partiel de {order.numero} enregistré.")
    elif order.reste_a_payer > 0:
        messages.success(
            request,
            f"Commande {order.numero} retirée ; un solde reste à recouvrer.",
        )
    else:
        messages.success(request, f"Commande {order.numero} retirée.")
    url = f"{reverse('pickup')}?done={order.tracking_uuid}"
    if is_htmx(request):
        return htmx_redirect(url)
    return redirect(url)
