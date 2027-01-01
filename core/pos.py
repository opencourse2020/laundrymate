from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils import timezone

from .constants import STANDARD_COLORS
from .forms import CheckoutForm
from .models import (
    Article,
    ArticleOption,
    Client,
    CommandeLigne,
    CouleurPersonnalisee,
    Paiement,
    Prestation,
    Remise,
    Tarif,
)
from .services import calculate_remise_montant, get_open_cash_session, money

POS_CART_KEY = "pos_cart"
POS_CLIENT_KEY = "pos_client_id"
POS_REMISE_ID_KEY = "pos_remise_id"
POS_EXTRA_REMISE_KEY = "pos_extra_remise"


def get_cart(session) -> list[dict]:
    cart = session.get(POS_CART_KEY) or []
    return cart if isinstance(cart, list) else []


def save_cart(session, cart: list[dict]) -> None:
    session[POS_CART_KEY] = cart
    session.modified = True


def get_selected_client(session) -> Client | None:
    client_id = session.get(POS_CLIENT_KEY)
    if not client_id:
        return None
    client = Client.objects.filter(pk=client_id).first()
    if not client:
        session.pop(POS_CLIENT_KEY, None)
    return client


def set_selected_client(session, client: Client) -> None:
    session[POS_CLIENT_KEY] = client.pk
    session.modified = True


def clear_selected_client(session) -> None:
    session.pop(POS_CLIENT_KEY, None)
    session.modified = True


def clear_pos_session(session) -> None:
    for key in (
        POS_CART_KEY,
        POS_CLIENT_KEY,
        POS_REMISE_ID_KEY,
        POS_EXTRA_REMISE_KEY,
        "pos_remise",
    ):
        session.pop(key, None)
    session.modified = True


def price_for(article_id: int, prestation_id: int) -> Decimal | None:
    tarif = Tarif.objects.filter(article_id=article_id, prestation_id=prestation_id).first()
    return tarif.prix if tarif else None


def add_to_cart(session, article: Article, prestation: Prestation) -> None:
    prix = price_for(article.pk, prestation.pk)
    if prix is None:
        raise ValidationError(
            f"Aucun tarif défini pour {article.nom} — {prestation.nom}. "
            "Ajoutez-le dans Catalogue avant de vendre cet article."
        )
    cart = get_cart(session)
    for line in cart:
        if (
            int(line.get("article_id", 0)) == article.pk
            and int(line.get("prestation_id", 0)) == prestation.pk
            and not line.get("option_id")
            and not line.get("couleurs")
            and not (line.get("reserves") or "").strip()
        ):
            line["quantite"] = min(int(line.get("quantite", 1)) + 1, 999)
            save_cart(session, cart)
            return
    cart.append(
        {
            "key": uuid.uuid4().hex,
            "article_id": article.pk,
            "prestation_id": prestation.pk,
            "option_id": None,
            "quantite": 1,
            "couleurs": [],
            "reserves": "",
        }
    )
    save_cart(session, cart)


def add_configured_line(
    session,
    article: Article,
    prestation: Prestation,
    *,
    quantity: int = 1,
    option: ArticleOption | None = None,
    colors: list[str] | None = None,
    genre: str = "",
    reserves: str = "",
) -> dict:
    """Add a fully configured order line after server-side validation."""
    if price_for(article.pk, prestation.pk) is None:
        raise ValidationError(
            f"Aucun tarif défini pour {article.nom} — {prestation.nom}."
        )
    try:
        quantity = int(quantity)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Quantité invalide.") from exc
    if quantity < 1 or quantity > 999:
        raise ValidationError("La quantité doit être comprise entre 1 et 999.")
    if option is not None and option.article_id != article.pk:
        raise ValidationError("L'option choisie n'appartient pas à cet article.")

    colors = list(dict.fromkeys(str(c).strip() for c in (colors or []) if str(c).strip()))
    valid_colors = {item["nom"] for item in STANDARD_COLORS} | set(
        CouleurPersonnalisee.objects.values_list("nom", flat=True)
    )
    unknown = [name for name in colors if name not in valid_colors]
    if unknown:
        raise ValidationError(f"Couleur inconnue : {unknown[0]}.")
    if len(colors) > quantity:
        raise ValidationError("Sélectionnez au maximum une couleur par article.")
    genre = str(genre or "").strip()
    if genre and genre not in {value for value, _label in CommandeLigne.Genre.choices}:
        raise ValidationError("Genre / âge invalide.")

    line = {
        "key": uuid.uuid4().hex,
        "article_id": article.pk,
        "prestation_id": prestation.pk,
        "option_id": option.pk if option else None,
        "quantite": quantity,
        "couleurs": colors,
        "genre": genre,
        "reserves": (reserves or "").strip()[:255],
    }
    cart = get_cart(session)
    cart.append(line)
    save_cart(session, cart)
    return line


def get_selected_remise(session) -> Remise | None:
    remise_id = session.get(POS_REMISE_ID_KEY)
    if not remise_id:
        return None
    remise = Remise.objects.filter(pk=remise_id).first()
    if remise is None:
        session.pop(POS_REMISE_ID_KEY, None)
        session.modified = True
    return remise


def set_selected_remise(session, remise: Remise | None) -> None:
    if remise:
        session[POS_REMISE_ID_KEY] = remise.pk
    else:
        session.pop(POS_REMISE_ID_KEY, None)
    session.modified = True


def get_extra_remise(session, subtotal: Decimal | None = None) -> Decimal:
    value = money(session.get(POS_EXTRA_REMISE_KEY, 0) or 0)
    if value < 0:
        value = Decimal("0.00")
    if subtotal is not None and value > subtotal:
        value = subtotal
    return value


def set_extra_remise(session, value) -> Decimal:
    value = money(value or 0)
    if value < 0:
        raise ValidationError("L'extra-remise ne peut pas être négative.")
    session[POS_EXTRA_REMISE_KEY] = str(value)
    session.modified = True
    return value


def cart_context(session) -> dict:
    cart = get_cart(session)
    article_ids = {int(line["article_id"]) for line in cart if line.get("article_id")}
    prestation_ids = {int(line["prestation_id"]) for line in cart if line.get("prestation_id")}
    option_ids = {
        int(line["option_id"]) for line in cart if line.get("option_id") not in (None, "")
    }

    article_map = Article.objects.in_bulk(article_ids) if article_ids else {}
    prestation_map = Prestation.objects.in_bulk(prestation_ids) if prestation_ids else {}
    option_map = ArticleOption.objects.in_bulk(option_ids) if option_ids else {}
    tarif_map = {
        (t.article_id, t.prestation_id): t.prix
        for t in Tarif.objects.filter(
            article_id__in=article_ids, prestation_id__in=prestation_ids
        )
    }
    options_by_article = {}
    genre_labels = dict(CommandeLigne.Genre.choices)
    if article_ids:
        for option in ArticleOption.objects.filter(article_id__in=article_ids).order_by("nom"):
            options_by_article.setdefault(option.article_id, []).append(option)

    lines = []
    cleaned_cart = []
    subtotal = Decimal("0.00")
    for line in cart:
        try:
            article = article_map[int(line["article_id"])]
            prestation = prestation_map[int(line["prestation_id"])]
        except (KeyError, TypeError, ValueError):
            continue
        try:
            quantity = max(1, min(999, int(line.get("quantite", 1))))
        except (TypeError, ValueError):
            quantity = 1
        colors = list(dict.fromkeys(str(c) for c in line.get("couleurs", []) if str(c)))
        colors = colors[:quantity]
        option = None
        if line.get("option_id") not in (None, ""):
            option = option_map.get(int(line["option_id"]))
            if option and option.article_id != article.pk:
                option = None
        genre = str(line.get("genre") or "").strip()
        if genre not in genre_labels:
            genre = ""
        price = tarif_map.get((article.pk, prestation.pk), Decimal("0.00"))
        total = price * quantity
        subtotal += total
        normalized = {
            "key": line.get("key") or uuid.uuid4().hex,
            "article_id": article.pk,
            "prestation_id": prestation.pk,
            "option_id": option.pk if option else None,
            "quantite": quantity,
            "couleurs": colors,
            "genre": genre,
            "reserves": (line.get("reserves") or "").strip(),
        }
        cleaned_cart.append(normalized)
        lines.append(
            {
                **normalized,
                "article": article,
                "prestation": prestation,
                "option": option,
                "prix": price,
                "total": total,
                "options": options_by_article.get(article.pk, []),
                "genre_label": genre_labels.get(genre, ""),
                "color_count": len(colors),
                "color_text": ", ".join(colors),
            }
        )
    if len(cleaned_cart) != len(cart):
        save_cart(session, cleaned_cart)

    subtotal = subtotal.quantize(Decimal("0.01"))
    remise = get_selected_remise(session)
    remise_montant = (
        calculate_remise_montant(subtotal, remise.pourcentage) if remise else Decimal("0.00")
    )
    remise_base = (subtotal - remise_montant).quantize(Decimal("0.01"))
    extra_remise = get_extra_remise(session, remise_base)
    total = (remise_base - extra_remise).quantize(Decimal("0.01"))
    custom_colors = list(CouleurPersonnalisee.objects.all())
    return {
        "lines": lines,
        "has_cart": bool(lines),
        "line_count": sum(line["quantite"] for line in lines),
        "subtotal": subtotal,
        "remise": remise,
        "remise_montant": remise_montant,
        "remise_base": remise_base,
        "extra_remise": extra_remise,
        "total": total,
        "client": get_selected_client(session),
        "cart_article_ids": {line["article"].pk for line in lines},
        "standard_colors": STANDARD_COLORS,
        "custom_colors": custom_colors,
        "genre_choices": CommandeLigne.Genre.choices,
        "remises": list(Remise.objects.all()),
        "prestations": list(Prestation.objects.all()),
    }


def checkout_initial(session, cart_ctx: dict | None = None) -> dict:
    now = timezone.localtime()
    initial_date = now.date() + timedelta(days=2)
    extra_remise = cart_ctx["extra_remise"] if cart_ctx else get_extra_remise(session)
    return {
        "retrait_date": initial_date.isoformat(),
        "retrait_heure": "18:00",
        "extra_remise": extra_remise,
        "payment_amount": 0,
        "payment_mode": Paiement.Mode.ESPECES,
    }


def build_pos_context(
    request,
    *,
    form: CheckoutForm | None = None,
    error: str | None = None,
    done_order=None,
    open_checkout_modal: bool = False,
) -> dict:
    session = request.session
    cart = cart_context(session)
    articles = list(Article.objects.all())
    prestations = list(Prestation.objects.all())
    if form is None:
        form = CheckoutForm(initial=checkout_initial(session, cart))
    selected_service = prestations[0] if prestations else None
    for prestation in prestations:
        if prestation.nom == "Nettoyage à sec":
            selected_service = prestation
            break
    return {
        "form": form,
        "error": error,
        "articles": articles,
        "prestations": prestations,
        "selected_service": selected_service,
        "done_order": done_order,
        "open_checkout_modal": open_checkout_modal,
        "active_cash_session": get_open_cash_session(),
        **cart,
    }


def client_search_results(query: str, limit: int = 8):
    qs = Client.objects.all()
    if query:
        qs = qs.filter(
            nom__icontains=query
        ) | qs.filter(
            telephone__icontains=query
        ) | qs.filter(
            email__icontains=query
        ) | qs.filter(
            numero_recu__icontains=query
        )
        qs = qs.distinct().order_by("nom")
    else:
        qs = qs.order_by("-created_at")
    return list(qs[:limit])
