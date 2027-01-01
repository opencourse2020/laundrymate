from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import Count, DecimalField, F, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from .constants import STANDARD_COLORS
from .models import (
    AjustementRetrait,
    Article,
    ArticleOption,
    AuditLog,
    CaisseSession,
    Client,
    Commande,
    CommandeLigne,
    CouleurPersonnalisee,
    Depense,
    OrderCounter,
    Paiement,
    Prestation,
    RecuCarnet,
    Remise,
    Tarif,
)

MONEY = Decimal("0.01")
ZERO = Decimal("0.00")
AFFICHAGE_MAX = 10000
AFFICHAGE_LOCK_KEY = 0x4C4D4146


def money(value) -> Decimal:
    try:
        return Decimal(str(value)).quantize(MONEY)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError("Montant invalide.") from exc


def calculate_remise_montant(subtotal, pourcentage) -> Decimal:
    try:
        percentage = Decimal(str(pourcentage or 0))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValidationError("Pourcentage de remise invalide.") from exc
    if percentage <= 0:
        return ZERO
    if percentage > Decimal("100"):
        raise ValidationError("Le pourcentage de remise ne peut pas dépasser 100 %.")
    return (Decimal(subtotal) * percentage / Decimal("100")).quantize(
        MONEY, rounding=ROUND_HALF_UP
    )


def audit(action: str, cible: str = "", details: dict | None = None, user=None) -> None:
    AuditLog.objects.create(action=action, cible=cible, details=details or {}, user=user)


def get_open_cash_session() -> CaisseSession | None:
    return (
        CaisseSession.objects.filter(statut=CaisseSession.Statut.OUVERTE)
        .order_by("-date_ouverture")
        .first()
    )


def next_order_number() -> str:
    """Generate the next monthly order number inside the current transaction."""
    prefix = timezone.localtime().strftime("%Y-%m-")
    counter, _ = OrderCounter.objects.select_for_update().get_or_create(
        key=prefix, defaults={"value": 0}
    )
    counter.value += 1
    counter.save(update_fields=["value"])
    return f"{prefix}{counter.value:04d}"


def next_affichage() -> int:
    """Return the lowest free 4-digit display number for an active order.

    The advisory lock serialises concurrent allocations. It is released when the
    surrounding order-creation transaction commits, so a number cannot be handed
    to two active orders at once. Retired and cancelled orders release their
    number because only active statuses are considered here.
    """
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [AFFICHAGE_LOCK_KEY])
    used = set(
        Commande.objects.filter(
            statut__in=Commande.STATUTS_AFFICHAGE_ACTIFS,
            affichage__isnull=False,
        ).values_list("affichage", flat=True)
    )
    for candidate in range(AFFICHAGE_MAX):
        if candidate not in used:
            return candidate
    raise ValidationError("Aucun numéro d'affichage n'est disponible. Libérez des commandes.")


def record_payment(order: Commande, amount, mode: str, user=None, session=None) -> Paiement:
    """Add a payment, update the order paid amount and attach an open cash session."""
    amount = money(amount)
    if amount <= 0:
        raise ValidationError("Le montant du paiement doit être supérieur à zéro.")
    valid_modes = {choice for choice, _label in Paiement.Mode.choices}
    if mode not in valid_modes:
        raise ValidationError("Mode de paiement invalide.")

    with transaction.atomic():
        locked = Commande.objects.select_for_update().get(pk=order.pk)
        if locked.est_annule:
            raise ValidationError("Impossible d'encaisser sur une commande annulée.")
        if amount > locked.reste_a_payer:
            raise ValidationError("Le montant dépasse le reste à payer de la commande.")
        caisse = session or get_open_cash_session()
        paiement = Paiement.objects.create(
            commande=locked,
            montant=amount,
            mode=mode,
            caisse_session=caisse if caisse and caisse.statut == CaisseSession.Statut.OUVERTE else None,
        )
        locked.montant_paye = locked.montant_paye + amount
        locked.save(update_fields=["montant_paye"])
        audit(
            "encaissement",
            locked.numero,
            {"montant": str(amount), "mode": mode, "caisse": caisse.pk if caisse else None},
            user,
        )
    order.refresh_from_db()
    return paiement


@transaction.atomic
def apply_pickup_adjustment(order: Commande, amount, user=None) -> AjustementRetrait:
    """Reduce the order total at pickup without refunding previous payments."""
    amount = money(amount)
    if amount <= 0:
        raise ValidationError("Le montant de l'ajustement doit être supérieur à zéro.")
    locked = Commande.objects.select_for_update().get(pk=order.pk)
    if locked.est_annule:
        raise ValidationError("Impossible d'ajuster une commande annulée.")
    if amount > locked.reste_a_payer:
        raise ValidationError(
            "L'ajustement ne peut pas dépasser le reste à payer de la commande."
        )
    locked.montant_total = (locked.montant_total - amount).quantize(MONEY)
    locked.montant_ajustement = (locked.montant_ajustement + amount).quantize(MONEY)
    locked.save(update_fields=["montant_total", "montant_ajustement"])
    actor = user if getattr(user, "is_authenticated", False) else None
    actor_name = actor.get_username() if actor else "Système"
    adjustment = AjustementRetrait.objects.create(
        commande=locked,
        montant=amount,
        utilisateur=actor,
        utilisateur_nom=actor_name,
    )
    audit(
        "ajustement_retrait",
        locked.numero,
        {
            "montant": str(amount),
            "utilisateur": actor_name,
            "total": str(locked.montant_total),
        },
        user,
    )
    return adjustment


def _resolve_cart_lines(cart_lines: list[dict]):
    if not cart_lines:
        raise ValidationError("Ajoutez au moins un article avant de valider le dépôt.")

    article_ids = {int(line["article_id"]) for line in cart_lines}
    prestation_ids = {int(line["prestation_id"]) for line in cart_lines}
    article_map = Article.objects.in_bulk(article_ids)
    prestation_map = Prestation.objects.in_bulk(prestation_ids)
    tarif_map = {
        (t.article_id, t.prestation_id): t.prix
        for t in Tarif.objects.filter(
            article_id__in=article_ids, prestation_id__in=prestation_ids
        )
    }
    option_ids = {
        int(line["option_id"]) for line in cart_lines if line.get("option_id") not in (None, "")
    }
    option_map = ArticleOption.objects.in_bulk(option_ids) if option_ids else {}
    custom_color_names = set(CouleurPersonnalisee.objects.values_list("nom", flat=True))
    valid_colors = {item["nom"] for item in STANDARD_COLORS} | custom_color_names
    valid_genres = {value for value, _label in CommandeLigne.Genre.choices}

    resolved = []
    for line in cart_lines:
        try:
            article = article_map[int(line["article_id"])]
            prestation = prestation_map[int(line["prestation_id"])]
        except (KeyError, TypeError, ValueError) as exc:
            raise ValidationError("Un article du panier n'existe plus. Retirez-le pour continuer.") from exc

        option = None
        if line.get("option_id") not in (None, ""):
            try:
                option = option_map[int(line["option_id"])]
            except (KeyError, TypeError, ValueError):
                option = None
            if not option or option.article_id != article.pk:
                raise ValidationError(f"L'option choisie pour {article.nom} n'est plus valide.")

        try:
            quantite = int(line.get("quantite", 1))
        except (TypeError, ValueError) as exc:
            raise ValidationError("Quantité invalide.") from exc
        if quantite < 1 or quantite > 999:
            raise ValidationError("La quantité doit être comprise entre 1 et 999.")

        prix = tarif_map.get((article.pk, prestation.pk))
        if prix is None:
            raise ValidationError(
                f"Aucun tarif n'est défini pour {article.nom} — {prestation.nom}. "
                "Définissez-le dans Catalogue."
            )

        colors = [str(c).strip() for c in line.get("couleurs", []) if str(c).strip()]
        colors = list(dict.fromkeys(colors))
        if len(colors) > quantite:
            raise ValidationError("Sélectionnez au maximum une couleur par article.")
        unknown = [name for name in colors if name not in valid_colors]
        if unknown:
            raise ValidationError(f"Couleur inconnue : {unknown[0]}.")

        genre = str(line.get("genre") or "").strip()
        if genre and genre not in valid_genres:
            raise ValidationError("Genre / âge invalide.")

        resolved.append(
            {
                "article": article,
                "prestation": prestation,
                "option": option,
                "prix": prix,
                "quantite": quantite,
                "couleurs": colors,
                "genre": genre,
                "reserves": str(line.get("reserves", "")).strip()[:255],
            }
        )
    return resolved


@transaction.atomic
def create_order(
    client: Client,
    cart_lines: list[dict],
    date_retrait_prevue: datetime,
    urgence: bool = False,
    notes: str = "",
    remise: Remise | None = None,
    extra_remise=0,
    payment_amount=0,
    payment_mode: str = Paiement.Mode.ESPECES,
    user=None,
) -> Commande:
    if not client:
        raise ValidationError("Sélectionnez un client avant de valider le dépôt.")
    if not client.pk:
        raise ValidationError("Client invalide.")

    resolved = _resolve_cart_lines(cart_lines)
    subtotal = sum((line["prix"] * line["quantite"] for line in resolved), ZERO)
    if remise is not None and not getattr(remise, "pk", None):
        raise ValidationError("La remise choisie est invalide.")
    remise_montant = (
        calculate_remise_montant(subtotal, remise.pourcentage)
        if remise is not None
        else ZERO
    )
    sous_total_apres_remise = (subtotal - remise_montant).quantize(MONEY)
    extra_remise = money(extra_remise or 0)
    if extra_remise < 0:
        raise ValidationError("L'extra-remise ne peut pas être négative.")
    if extra_remise > sous_total_apres_remise:
        raise ValidationError("L'extra-remise dépasse le sous-total après remise.")
    total = (sous_total_apres_remise - extra_remise).quantize(MONEY)
    payment_amount = money(payment_amount or 0)
    if payment_amount < 0:
        raise ValidationError("Le montant du paiement ne peut pas être négatif.")
    if payment_amount > total:
        raise ValidationError("Le paiement initial dépasse le total de la commande.")
    if payment_amount > 0 and payment_mode not in {mode for mode, _ in Paiement.Mode.choices}:
        raise ValidationError("Mode de paiement invalide.")

    if timezone.is_naive(date_retrait_prevue):
        date_retrait_prevue = timezone.make_aware(date_retrait_prevue)

    affichage = next_affichage()
    order = None
    for attempt in range(4):
        try:
            with transaction.atomic():
                order = Commande.objects.create(
                    numero=next_order_number(),
                    affichage=affichage,
                    client=client,
                    date_retrait_prevue=date_retrait_prevue,
                    urgence=bool(urgence),
                    notes=(notes or "").strip(),
                    remise=remise,
                    remise_nom=remise.nom if remise else "",
                    remise_pourcentage=remise.pourcentage if remise else Decimal("0.00"),
                    remise_montant=remise_montant,
                    extra_remise=extra_remise,
                    montant_total=total,
                    statut=Commande.Statut.RECU,
                )
            break
        except IntegrityError:
            if attempt == 3:
                raise ValidationError("Le numéro de commande n'a pas pu être généré. Réessayez.")

    for line in resolved:
        CommandeLigne.objects.create(
            commande=order,
            article=line["article"],
            article_option=line["option"],
            article_option_nom=line["option"].nom if line["option"] else "",
            prestation=line["prestation"],
            prix_unitaire=line["prix"],
            quantite=line["quantite"],
            reserves=line["reserves"],
            couleur=", ".join(line["couleurs"]),
            genre=line["genre"],
            statut=CommandeLigne.Statut.RECU,
        )

    if payment_amount > 0:
        record_payment(order, payment_amount, payment_mode, user=user)

    audit(
        "creation_commande",
        order.numero,
        {
            "client_id": client.pk,
            "total": str(total),
            "lignes": len(resolved),
            "affichage": affichage,
            "remise": remise.nom if remise else "",
            "remise_montant": str(remise_montant),
            "extra_remise": str(extra_remise),
        },
        user,
    )
    return order


@transaction.atomic
def advance_line(line_id: int, user=None) -> Commande:
    line = CommandeLigne.objects.select_for_update().select_related("commande").get(pk=line_id)
    order = Commande.objects.select_for_update().get(pk=line.commande_id)
    if order.est_annule:
        raise ValidationError("Impossible de modifier une commande annulée.")
    if order.est_retire:
        raise ValidationError("Cette commande a déjà été retirée.")
    if not line.peut_avancer:
        return order
    line.statut = line.prochaine_etape
    line.save(update_fields=["statut"])

    statuses = list(order.lignes.values_list("statut", flat=True))
    undelivered = [status for status in statuses if status != CommandeLigne.Statut.RETIRE]
    delivered_any = len(undelivered) != len(statuses)
    if not undelivered:
        order.statut = Commande.Statut.RETIRE
    elif all(status == CommandeLigne.Statut.PRET for status in undelivered):
        order.statut = Commande.Statut.PARTIEL if delivered_any else Commande.Statut.PRET
    else:
        order.statut = Commande.Statut.PARTIEL if delivered_any else Commande.Statut.PRODUCTION
    order.save(update_fields=["statut"])
    audit("avancement_ligne", order.numero, {"ligne": line.pk, "statut": line.statut}, user)
    return order


@transaction.atomic
def mark_order_ready(order: Commande, user=None) -> Commande:
    order = Commande.objects.select_for_update().get(pk=order.pk)
    if order.est_annule or order.est_retire:
        raise ValidationError("Cette commande ne peut plus être modifiée.")
    undelivered = order.lignes.exclude(statut=CommandeLigne.Statut.RETIRE)
    if not undelivered.exists():
        raise ValidationError("Aucun article restant à préparer.")
    undelivered.update(statut=CommandeLigne.Statut.PRET)
    order.statut = (
        Commande.Statut.PARTIEL
        if order.lignes.filter(statut=CommandeLigne.Statut.RETIRE).exists()
        else Commande.Statut.PRET
    )
    order.save(update_fields=["statut"])
    audit("commande_prete", order.numero, {}, user)
    return order


@transaction.atomic
def cancel_order(order: Commande, user=None) -> Commande:
    order = Commande.objects.select_for_update().get(pk=order.pk)
    if order.est_annule:
        raise ValidationError("Cette commande est déjà annulée.")
    if order.est_retire:
        raise ValidationError("Une commande retirée ne peut pas être annulée.")
    if order.lignes.filter(statut=CommandeLigne.Statut.RETIRE).exists():
        raise ValidationError(
            "Des articles ont déjà été retirés ; la commande ne peut plus être annulée."
        )
    if order.montant_paye > 0:
        raise ValidationError(
            "Cette commande contient déjà un paiement. Aucun remboursement automatique n'est disponible."
        )
    order.statut = Commande.Statut.ANNULE
    order.save(update_fields=["statut"])
    audit("annulation_commande", order.numero, {}, user)
    return order


@transaction.atomic
def pickup_order(
    order: Commande,
    mode: str | None = None,
    user=None,
    line_ids=None,
    payment_amount=None,
) -> Commande:
    order = Commande.objects.select_for_update().select_related("client").get(pk=order.pk)
    if order.est_retire:
        raise ValidationError("Cette commande a déjà été retirée.")
    if order.est_annule:
        raise ValidationError("Cette commande est annulée.")
    lines = list(order.lignes.select_for_update().all())
    if not lines:
        raise ValidationError("Cette commande ne contient aucun article.")
    if line_ids is None:
        selected = [
            line for line in lines if line.statut != CommandeLigne.Statut.RETIRE
        ]
    else:
        try:
            requested = {int(value) for value in line_ids}
        except (TypeError, ValueError) as exc:
            raise ValidationError("Sélection d'articles invalide.") from exc
        known = {line.pk for line in lines}
        if requested - known:
            raise ValidationError("Un article sélectionné n'appartient pas à cette commande.")
        selected = [line for line in lines if line.pk in requested]
        if not selected:
            raise ValidationError("Sélectionnez au moins un article à retirer.")
        if any(line.statut == CommandeLigne.Statut.RETIRE for line in selected):
            raise ValidationError("Un article sélectionné a déjà été retiré.")
        if any(line.statut != CommandeLigne.Statut.PRET for line in selected):
            raise ValidationError("Seuls les articles prêts peuvent être retirés.")
    if not selected:
        raise ValidationError("Aucun article prêt à retirer sur cette commande.")

    if payment_amount is None:
        payment_amount = order.reste_a_payer
    else:
        payment_amount = money(payment_amount)
    if payment_amount < 0:
        raise ValidationError("Le montant encaissé ne peut pas être négatif.")
    if payment_amount > order.reste_a_payer:
        raise ValidationError("Le montant encaissé dépasse le reste à payer.")
    outstanding = (order.reste_a_payer - payment_amount).quantize(MONEY)
    if outstanding > 0 and order.client.type == Client.Type.PASSAGE:
        raise ValidationError(
            "Un client de passage doit régler la totalité de la commande."
        )
    if payment_amount > 0:
        if not mode:
            raise ValidationError("Choisissez un mode de paiement pour encaisser le montant.")
        record_payment(order, payment_amount, mode, user=user)
        order.refresh_from_db(fields=["montant_paye"])

    selected_ids = [line.pk for line in selected]
    order.lignes.filter(pk__in=selected_ids).update(statut=CommandeLigne.Statut.RETIRE)
    remaining = order.lignes.exclude(statut=CommandeLigne.Statut.RETIRE).exists()
    order.statut = Commande.Statut.PARTIEL if remaining else Commande.Statut.RETIRE
    order.save(update_fields=["statut"])
    audit(
        "retrait_commande",
        order.numero,
        {
            "lignes": selected_ids,
            "partiel": remaining,
            "montant_encaisse": str(payment_amount),
            "solde": str(order.reste_a_payer),
        },
        user,
    )
    return order


@transaction.atomic
def open_cash_session(fond_caisse=0, operateur: str = "", user=None) -> CaisseSession:
    if get_open_cash_session():
        raise ValidationError("Une session de caisse est déjà ouverte.")
    fond = money(fond_caisse or 0)
    if fond < 0:
        raise ValidationError("Le fond de caisse ne peut pas être négatif.")
    try:
        session = CaisseSession.objects.create(
            fond_caisse=fond,
            operateur=(operateur or "").strip()[:120] or "Caissier",
            statut=CaisseSession.Statut.OUVERTE,
        )
    except IntegrityError as exc:
        raise ValidationError("Une session de caisse est déjà ouverte.") from exc
    audit("ouverture_caisse", str(session.pk), {"fond": str(fond)}, user)
    return session


@transaction.atomic
def add_expense(session: CaisseSession, amount, reason: str, user=None) -> Depense:
    locked = CaisseSession.objects.select_for_update().get(pk=session.pk)
    if locked.statut != CaisseSession.Statut.OUVERTE:
        raise ValidationError("La session de caisse est clôturée.")
    amount = money(amount)
    if amount <= 0:
        raise ValidationError("Le montant de la dépense doit être supérieur à zéro.")
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Le motif de la dépense est obligatoire.")
    expense = Depense.objects.create(
        caisse_session=locked, montant=amount, motif=reason[:255]
    )
    audit("depense", str(locked.pk), {"montant": str(amount), "motif": reason}, user)
    return expense


@transaction.atomic
def close_cash_session(session: CaisseSession, counted_total, user=None) -> CaisseSession:
    locked = (
        CaisseSession.objects.select_for_update()
        .prefetch_related("paiements", "depenses")
        .get(pk=session.pk)
    )
    if locked.statut != CaisseSession.Statut.OUVERTE:
        raise ValidationError("Cette session est déjà clôturée.")
    counted = money(counted_total)
    if counted < 0:
        raise ValidationError("Le total réel ne peut pas être négatif.")
    cash = sum(
        (p.montant for p in locked.paiements.all() if p.mode == Paiement.Mode.ESPECES),
        ZERO,
    )
    expenses = sum((d.montant for d in locked.depenses.all()), ZERO)
    theoretical = (locked.fond_caisse + cash - expenses).quantize(MONEY)
    locked.statut = CaisseSession.Statut.CLOTUREE
    locked.date_cloture = timezone.now()
    locked.total_theorique = theoretical
    locked.total_reel = counted
    locked.ecart = (counted - theoretical).quantize(MONEY)
    locked.save(
        update_fields=[
            "statut",
            "date_cloture",
            "total_theorique",
            "total_reel",
            "ecart",
        ]
    )
    audit(
        "cloture_caisse",
        str(locked.pk),
        {"theorique": str(theoretical), "reel": str(counted), "ecart": str(locked.ecart)},
        user,
    )
    return locked


def next_receipt_number() -> str:
    with transaction.atomic():
        carnet = (
            RecuCarnet.objects.select_for_update()
            .filter(actif=True)
            .order_by("-created_at")
            .first()
        )
        if not carnet or carnet.epuise:
            return ""
        number = carnet.prochain
        carnet.prochain += 1
        carnet.save(update_fields=["prochain"])
        return f"{number:04d}"


def create_passage_client(user=None) -> Client:
    with transaction.atomic():
        numero = next_receipt_number()
        client = Client.objects.create(type=Client.Type.PASSAGE, numero_recu=numero)
        audit("client_passage", client.display_name, {"numero_recu": numero}, user)
        return client


@transaction.atomic
def create_receipt_book(debut: int) -> RecuCarnet:
    try:
        debut = int(debut)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Numéro de début invalide.") from exc
    if debut < 0 or debut > 9900:
        raise ValidationError("Le numéro de début doit être compris entre 0 et 9900.")
    fin = debut + 99
    if RecuCarnet.objects.filter(debut__lte=fin, fin__gte=debut).exists():
        raise ValidationError("Cette plage de numéros chevauche un carnet existant.")
    RecuCarnet.objects.filter(actif=True).update(actif=False)
    carnet = RecuCarnet.objects.create(debut=debut, fin=fin, prochain=debut, actif=True)
    return carnet


@transaction.atomic
def activate_receipt_book(carnet: RecuCarnet) -> RecuCarnet:
    carnet = RecuCarnet.objects.select_for_update().get(pk=carnet.pk)
    if carnet.epuise:
        raise ValidationError("Ce carnet est épuisé.")
    RecuCarnet.objects.filter(actif=True).update(actif=False)
    carnet.actif = True
    carnet.save(update_fields=["actif"])
    return carnet


def cash_session_summary(session: CaisseSession) -> dict:
    payments = list(session.paiements.all())
    expenses = list(session.depenses.all())
    total_cash = sum((p.montant for p in payments if p.mode == Paiement.Mode.ESPECES), ZERO)
    total_expenses = sum((d.montant for d in expenses), ZERO)
    theoretical = (session.fond_caisse + total_cash - total_expenses).quantize(MONEY)
    by_mode = {}
    for mode, _label in Paiement.Mode.choices:
        by_mode[mode] = sum((p.montant for p in payments if p.mode == mode), ZERO)
    return {
        "payments": sorted(payments, key=lambda p: p.date_paiement, reverse=True),
        "expenses": sorted(expenses, key=lambda d: d.date_depense, reverse=True),
        "total_cash": total_cash,
        "total_expenses": total_expenses,
        "total_collected": sum((p.montant for p in payments), ZERO),
        "theoretical": theoretical,
        "by_mode": by_mode,
    }


def dashboard_data() -> dict:
    now = timezone.now()
    local_now = timezone.localtime(now)
    today = local_now.date()
    tz = timezone.get_current_timezone()
    day_start = timezone.make_aware(datetime.combine(today, time.min), tz)
    day_end = day_start + timedelta(days=1)

    payments_today = Paiement.objects.filter(
        date_paiement__gte=day_start, date_paiement__lt=day_end
    )
    ca_jour = payments_today.aggregate(total=Sum("montant"))["total"] or ZERO
    commandes_jour = Commande.objects.filter(
        date_depot__gte=day_start, date_depot__lt=day_end
    ).count()

    active_statuses = [
        Commande.Statut.RECU,
        Commande.Statut.PRODUCTION,
        Commande.Statut.PRET,
        Commande.Statut.PARTIEL,
    ]
    active = Commande.objects.filter(statut__in=active_statuses)
    pending_production = active.filter(
        lignes__statut__in=[
            CommandeLigne.Statut.RECU,
            CommandeLigne.Statut.LAVAGE,
            CommandeLigne.Statut.REPASSAGE,
        ]
    ).distinct()
    ready_for_pickup = active.filter(lignes__statut=CommandeLigne.Statut.PRET).distinct()
    en_cours = pending_production.count()
    pretes = ready_for_pickup.count()
    en_retard = pending_production.filter(date_retrait_prevue__lt=now).count()
    urgences = pending_production.filter(urgence=True).count()
    unpaid_qs = Commande.objects.exclude(statut=Commande.Statut.ANNULE).filter(
        montant_total__gt=F("montant_paye")
    )
    impayes = unpaid_qs.count()
    impayes_montant = unpaid_qs.aggregate(
        total=Sum(
            F("montant_total") - F("montant_paye"),
            output_field=DecimalField(max_digits=12, decimal_places=2),
        )
    )["total"] or ZERO

    start_evolution = day_start - timedelta(days=6)
    grouped = (
        Paiement.objects.filter(date_paiement__gte=start_evolution, date_paiement__lt=day_end)
        .annotate(day=TruncDate("date_paiement", tzinfo=tz))
        .values("day")
        .annotate(total=Sum("montant"))
    )
    by_day = {row["day"]: row["total"] for row in grouped}
    weekdays = ["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"]
    evolution = []
    for offset in range(7):
        day = today - timedelta(days=6 - offset)
        total = by_day.get(day, ZERO)
        evolution.append(
            {
                "date": day,
                "label": weekdays[day.weekday()],
                "day": day.strftime("%d/%m"),
                "total": total,
            }
        )
    max_evolution = max((item["total"] for item in evolution), default=ZERO) or ZERO
    for item in evolution:
        if max_evolution > 0:
            item["height"] = int(round(item["total"] / max_evolution * 100))
        else:
            item["height"] = 0

    top_services = list(
        CommandeLigne.objects.exclude(commande__statut=Commande.Statut.ANNULE)
        .values("prestation__nom")
        .annotate(
            total=Sum(
                F("prix_unitaire") * F("quantite"),
                output_field=DecimalField(max_digits=12, decimal_places=2),
            ),
            count=Count("id"),
        )
        .order_by("-total")[:5]
    )
    top_max = top_services[0]["total"] if top_services else ZERO
    for item in top_services:
        item["width"] = int(round(item["total"] / top_max * 100)) if top_max else 0

    production_queue = list(
        pending_production
        .select_related("client")
        .prefetch_related("lignes__article", "lignes__prestation")
        .order_by("-urgence", "date_retrait_prevue")[:6]
    )
    ready_orders = list(
        ready_for_pickup
        .select_related("client")
        .order_by("-urgence", "date_retrait_prevue")[:5]
    )
    recent_orders = list(
        Commande.objects.select_related("client").order_by("-date_depot")[:5]
    )

    return {
        "ca_jour": ca_jour,
        "commandes_jour": commandes_jour,
        "en_cours": en_cours,
        "pretes": pretes,
        "en_retard": en_retard,
        "urgences": urgences,
        "impayes": impayes,
        "impayes_montant": impayes_montant,
        "evolution": evolution,
        "top_services": top_services,
        "production_queue": production_queue,
        "ready_orders": ready_orders,
        "recent_orders": recent_orders,
        "active_count": active.count(),
    }
