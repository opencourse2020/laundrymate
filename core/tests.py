from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    AjustementRetrait,
    Article,
    ArticleOption,
    CaisseSession,
    Client,
    Commande,
    CommandeLigne,
    Paiement,
    Prestation,
    RecuCarnet,
    Remise,
    Tarif,
)
from .services import (
    add_expense,
    advance_line,
    apply_pickup_adjustment,
    cancel_order,
    close_cash_session,
    create_order,
    create_passage_client,
    create_receipt_book,
    dashboard_data,
    mark_order_ready,
    open_cash_session,
    pickup_order,
    record_payment,
)

User = get_user_model()


class LaundryTestData(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user(
            username="owner", password="owner-pass", is_staff=True
        )
        cls.other_user = User.objects.create_user(
            username="viewer", password="viewer-pass", is_staff=False
        )
        cls.customer = Client.objects.create(
            nom="Dupont Jean", telephone="+212600000001", type=Client.Type.PARTICULIER
        )
        cls.walkin = Client.objects.create(type=Client.Type.PASSAGE, numero_recu="0042")
        cls.pressing = Prestation.objects.create(nom="Nettoyage à sec")
        cls.washing = Prestation.objects.create(nom="Lavage")
        cls.shirt = Article.objects.create(nom="Chemise", description="Chemise test")
        cls.jacket = Article.objects.create(nom="Veste", description="Veste test")
        cls.chemin = Tarif.objects.create(
            article=cls.shirt, prestation=cls.pressing, prix=Decimal("15.00")
        )
        cls.lavage = Tarif.objects.create(
            article=cls.shirt, prestation=cls.washing, prix=Decimal("10.00")
        )
        cls.jacket_tarif = Tarif.objects.create(
            article=cls.jacket, prestation=cls.pressing, prix=Decimal("35.00")
        )

    def setUp(self):
        self.client.force_login(self.owner)

    def line(self, article=None, prestation=None, quantity=1, **extra):
        article = article or self.shirt
        prestation = prestation or self.pressing
        return {
            "article_id": article.pk,
            "prestation_id": prestation.pk,
            "option_id": None,
            "quantite": quantity,
            "couleurs": [],
            "genre": "",
            "reserves": "",
            **extra,
        }

    def make_order(self, **kwargs):
        defaults = {
            "client": self.customer,
            "cart_lines": [self.line()],
            "date_retrait_prevue": timezone.now() + timedelta(days=2),
        }
        defaults.update(kwargs)
        return create_order(**defaults)


@override_settings(ALLOWED_HOSTS=["testserver", "localhost"])
class AccessTests(LaundryTestData):
    def test_anonymous_is_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(reverse("pos"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_owner_can_open_pos(self):
        response = self.client.get(reverse("pos"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Point de vente")
        self.assertContains(response, "Valider le dépôt")

    def test_owner_can_open_password_change_page(self):
        response = self.client.get(reverse("password_change"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Changer le mot de passe")

    def test_non_staff_is_forbidden(self):
        self.client.force_login(self.other_user)
        response = self.client.get(reverse("pos"))
        self.assertEqual(response.status_code, 403)

    def test_non_staff_cannot_login(self):
        self.client.logout()
        response = self.client.post(
            reverse("login"), {"username": "viewer", "password": "viewer-pass"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_public_tracking_hides_customer_identity(self):
        order = self.make_order()
        self.client.logout()
        response = self.client.get(reverse("tracking", args=[order.tracking_uuid]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, order.numero)
        self.assertNotContains(response, self.customer.telephone)
        self.assertNotContains(response, self.customer.nom)
        self.assertContains(response, "Accès personnel au retrait")
        self.assertEqual(
            response.context["next_url"],
            f"{reverse('pickup')}?order={order.pk}",
        )

    def test_staff_qr_scan_redirects_to_pickup_order(self):
        order = self.make_order()
        response = self.client.get(reverse("tracking", args=[order.tracking_uuid]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response["Location"], f"{reverse('pickup')}?order={order.pk}"
        )

    def test_tracking_staff_link_logs_in_to_the_scanned_order(self):
        order = self.make_order()
        self.client.logout()
        tracking_page = self.client.get(
            reverse("tracking", args=[order.tracking_uuid])
        )
        next_url = tracking_page.context["next_url"]
        response = self.client.post(
            reverse("login"),
            {
                "username": "owner",
                "password": "owner-pass",
                "next": next_url,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], next_url)

    def test_health_endpoint_is_public(self):
        self.client.logout()
        response = self.client.get(reverse("health"))
        self.assertEqual(response.status_code, 200)


@override_settings(ALLOWED_HOSTS=["testserver", "localhost"])
class OrderServiceTests(LaundryTestData):
    def test_order_uses_server_prices_and_discount(self):
        order = self.make_order(
            cart_lines=[self.line(quantity=2, couleurs=["Blanc", "Bleu"])],
            extra_remise=Decimal("5.00"),
        )
        self.assertEqual(order.montant_total, Decimal("25.00"))
        self.assertEqual(order.extra_remise, Decimal("5.00"))
        line = order.lignes.get()
        self.assertEqual(line.prix_unitaire, Decimal("15.00"))
        self.assertEqual(line.total, Decimal("30.00"))
        self.assertEqual(line.couleur, "Blanc, Bleu")
        self.assertTrue(order.numero.endswith("-0001"))

    def test_percentage_remise_applies_before_extra_remise(self):
        remise = Remise.objects.create(
            nom="Fidélité", description="Client fidèle", pourcentage=Decimal("10.00")
        )
        order = self.make_order(
            cart_lines=[self.line(prestation=self.washing, quantity=2)],
            remise=remise,
            extra_remise=Decimal("4.00"),
        )
        self.assertEqual(order.montant_total, Decimal("14.00"))
        self.assertEqual(order.sous_total, Decimal("20.00"))
        self.assertEqual(order.remise, remise)
        self.assertEqual(order.remise_nom, "Fidélité")
        self.assertEqual(order.remise_pourcentage, Decimal("10.00"))
        self.assertEqual(order.remise_montant, Decimal("2.00"))
        self.assertEqual(order.extra_remise, Decimal("4.00"))

    def test_extra_remise_is_validated_after_percentage_remise(self):
        remise = Remise.objects.create(
            nom="Fidélité", pourcentage=Decimal("10.00")
        )
        with self.assertRaises(ValidationError):
            self.make_order(
                cart_lines=[self.line(prestation=self.washing, quantity=2)],
                remise=remise,
                extra_remise=Decimal("19.00"),
            )

    def test_missing_tariff_is_rejected(self):
        article = Article.objects.create(nom="Sans tarif")
        with self.assertRaises(ValidationError):
            self.make_order(cart_lines=[self.line(article=article)])

    def test_colours_cannot_exceed_quantity(self):
        with self.assertRaises(ValidationError):
            self.make_order(
                cart_lines=[self.line(quantity=1, couleurs=["Blanc", "Bleu"])]
            )

    def test_order_numbers_are_sequential(self):
        first = self.make_order()
        second = self.make_order()
        self.assertTrue(first.numero.endswith("-0001"))
        self.assertTrue(second.numero.endswith("-0002"))

    def test_display_numbers_are_four_digits_and_reusable(self):
        first = self.make_order()
        second = self.make_order()
        self.assertEqual(first.affichage, 0)
        self.assertEqual(second.affichage, 1)
        self.assertEqual(first.affichage_display, "0000")
        self.assertEqual(second.affichage_display, "0001")

        pickup_order(first, mode=Paiement.Mode.ESPECES)
        third = self.make_order()
        self.assertEqual(third.affichage, 0)
        self.assertEqual(second.affichage, 1)

    def test_display_number_is_released_when_order_is_cancelled(self):
        first = self.make_order()
        self.make_order()
        cancel_order(first)
        third = self.make_order()
        self.assertEqual(third.affichage, 0)

    def test_line_genre_is_saved_and_validated(self):
        order = self.make_order(cart_lines=[self.line(genre="homme")])
        self.assertEqual(order.lignes.get().genre, "homme")
        with self.assertRaises(ValidationError):
            self.make_order(cart_lines=[self.line(genre="inconnu")])

    def test_payment_cannot_exceed_balance(self):
        order = self.make_order()
        with self.assertRaises(ValidationError):
            record_payment(order, Decimal("99.00"), Paiement.Mode.ESPECES)
        order.refresh_from_db()
        self.assertEqual(order.montant_paye, Decimal("0.00"))

    def test_pickup_requires_payment_of_balance(self):
        order = self.make_order(
            payment_amount=Decimal("5.00"), payment_mode=Paiement.Mode.ESPECES
        )
        with self.assertRaises(ValidationError):
            pickup_order(order, mode=None)
        order.refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.RECU)
        pickup_order(order, mode=Paiement.Mode.ESPECES)
        order.refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.RETIRE)
        self.assertEqual(order.montant_paye, Decimal("15.00"))
        self.assertFalse(
            order.lignes.exclude(statut=CommandeLigne.Statut.RETIRE).exists()
        )

    def test_lines_advance_until_order_is_ready(self):
        order = self.make_order(
            cart_lines=[self.line(), self.line(prestation=self.washing)]
        )
        lines = list(order.lignes.all())
        for line in lines:
            advance_line(line.pk)
            advance_line(line.pk)
            advance_line(line.pk)
        order.refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.PRET)
        self.assertTrue(all(line.statut == CommandeLigne.Statut.PRET for line in order.lignes.all()))

    def test_mark_ready_cancels_and_guards_paid_cancellation(self):
        order = self.make_order()
        mark_order_ready(order)
        order.refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.PRET)

        paid = self.make_order(
            payment_amount=Decimal("5.00"), payment_mode=Paiement.Mode.ESPECES
        )
        with self.assertRaises(ValidationError):
            cancel_order(paid)
        unpaid = self.make_order()
        cancel_order(unpaid)
        unpaid.refresh_from_db()
        self.assertEqual(unpaid.statut, Commande.Statut.ANNULE)

    def test_cash_session_flow(self):
        session = open_cash_session(Decimal("100.00"), "Caissier", user=self.owner)
        with self.assertRaises(ValidationError):
            open_cash_session(Decimal("50.00"), "Autre")
        order = self.make_order(
            cart_lines=[self.line(quantity=2)],
            payment_amount=Decimal("20.00"),
            payment_mode=Paiement.Mode.ESPECES,
        )
        card_payment = record_payment(order, Decimal("10.00"), Paiement.Mode.CARTE)
        self.assertEqual(card_payment.caisse_session_id, session.pk)
        add_expense(session, Decimal("20.00"), "Produit")
        session = close_cash_session(session, Decimal("100.00"))
        self.assertEqual(session.total_theorique, Decimal("100.00"))
        self.assertEqual(session.ecart, Decimal("0.00"))
        self.assertEqual(session.statut, CaisseSession.Statut.CLOTUREE)

    def test_receipt_book_numbers_passage_clients(self):
        create_receipt_book(100)
        first = create_passage_client()
        second = create_passage_client()
        self.assertEqual(first.numero_recu, "0100")
        self.assertEqual(second.numero_recu, "0101")
        self.assertEqual(RecuCarnet.objects.get().prochain, 102)

    def test_dashboard_metrics(self):
        self.make_order(
            payment_amount=Decimal("15.00"), payment_mode=Paiement.Mode.ESPECES
        )
        data = dashboard_data()
        self.assertEqual(data["ca_jour"], Decimal("15.00"))
        self.assertEqual(data["commandes_jour"], 1)
        self.assertEqual(data["active_count"], 1)
        self.assertGreaterEqual(len(data["evolution"]), 7)


@override_settings(ALLOWED_HOSTS=["testserver", "localhost"])
class PosViewTests(LaundryTestData):
    def _select_customer(self):
        response = self.client.post(
            reverse("pos_client_select", args=[self.customer.pk])
        )
        self.assertEqual(response.status_code, 200)

    def _add_shirt(self):
        response = self.client.post(
            reverse("pos_cart_add"),
            {"article_id": self.shirt.pk, "prestation_id": self.pressing.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Chemise")

    def test_article_modal_sections_are_in_required_order(self):
        option = ArticleOption.objects.create(article=self.shirt, nom="Manches longues")
        response = self.client.get(
            reverse("pos_article_choose", args=[self.shirt.pk]),
            {"prestation_id": self.pressing.pk},
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        first = html.index('<span class="step-pill">1</span>Option de l\'article')
        second = html.index('<span class="step-pill">2</span>Genre / âge')
        third = html.index('<span class="step-pill">3</span>Prestation')
        fourth = html.index('<span class="step-pill">4</span>Couleurs')
        self.assertLess(first, second)
        self.assertLess(second, third)
        self.assertLess(third, fourth)
        self.assertContains(response, "Manches longues")
        for label in ["Homme", "Femme", "Garçon", "Fille"]:
            self.assertContains(response, label)
        self.assertContains(response, "img/genres/homme.webp")
        self.assertContains(response, "15,00 DH")
        self.assertEqual(
            response.context["selected_service_id"], self.pressing.pk
        )
        self.assertEqual(response.context["selected_option_id"], None)
        self.assertEqual(response.context["selected_genre"], "")
        self.assertIn(option, response.context["options"])

    def test_article_modal_falls_back_when_service_is_not_tariffed(self):
        response = self.client.get(
            reverse("pos_article_choose", args=[self.jacket.pk]),
            {"prestation_id": self.washing.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["selected_service_id"], self.pressing.pk)
        self.assertContains(response, "Non tarifé")

    def test_article_modal_add_creates_configured_cart_line(self):
        option = ArticleOption.objects.create(article=self.shirt, nom="Manches courtes")
        response = self.client.post(
            reverse("pos_article_add"),
            {
                "article_id": self.shirt.pk,
                "option_id": option.pk,
                "prestation_id": self.pressing.pk,
                "quantite": "2",
                "couleurs": ["Blanc", "Bleu"],
                "genre": "homme",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Trigger"], "articleAdded")
        line = self.client.session["pos_cart"][0]
        self.assertEqual(line["option_id"], option.pk)
        self.assertEqual(line["quantite"], 2)
        self.assertEqual(line["couleurs"], ["Blanc", "Bleu"])
        self.assertEqual(line["genre"], "homme")

    def test_article_modal_requires_genre_age(self):
        response = self.client.post(
            reverse("pos_article_add"),
            {
                "article_id": self.shirt.pk,
                "prestation_id": self.pressing.pk,
                "quantite": "1",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choisissez Homme, Femme, Garçon ou Fille")
        self.assertNotIn("pos_cart", self.client.session)

    def test_article_modal_validation_retargets_to_modal(self):
        response = self.client.post(
            reverse("pos_article_add"),
            {
                "article_id": self.shirt.pk,
                "prestation_id": self.pressing.pk,
                "quantite": "1",
                "couleurs": ["Blanc", "Bleu"],
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Retarget"], "#article-modal-content")
        self.assertContains(response, "Sélectionnez au maximum une couleur par article")
        self.assertNotIn("pos_cart", self.client.session)

    def test_ticket_prints_details_without_option_or_color_labels(self):
        option = ArticleOption.objects.create(article=self.shirt, nom="Manches longues")
        order = self.make_order(
            cart_lines=[
                self.line(option_id=option.pk, couleurs=["Blanc"], genre="femme"),
                self.line(article=self.jacket, prestation=self.pressing),
            ]
        )
        request = RequestFactory().get("/", HTTP_HOST="localhost")
        html = render_to_string(
            "partials/ticket.html",
            {"order": order, "request": request, "print_only": True},
        )
        self.assertIn("Manches longues", html)
        self.assertIn("Femme", html)
        self.assertIn("Blanc", html)
        self.assertIn("Affichage", html)
        self.assertIn("0000", html)
        self.assertNotIn("Option :", html)
        self.assertNotIn("Couleur :", html)

    def test_ticket_prints_percentage_remise_then_extra_remise(self):
        remise = Remise.objects.create(
            nom="Fidélité", pourcentage=Decimal("10.00")
        )
        order = self.make_order(
            cart_lines=[self.line(prestation=self.washing, quantity=2)],
            remise=remise,
            extra_remise=Decimal("4.00"),
        )
        request = RequestFactory().get("/", HTTP_HOST="localhost")
        html = render_to_string(
            "partials/ticket.html",
            {"order": order, "request": request, "print_only": True},
        )
        self.assertIn("Remise · Fidélité (10%)", html)
        self.assertIn("Extra-Remise", html)
        self.assertIn("14,00 DH", html)

    def test_remise_is_applied_before_extra_remise_at_checkout(self):
        self._select_customer()
        self._add_shirt()
        key = self.client.session["pos_cart"][0]["key"]
        self.client.post(
            reverse("pos_line_update", args=[key]),
            {"field": "quantity", "quantite": "2"},
        )
        remise = Remise.objects.create(
            nom="Fidélité", pourcentage=Decimal("10.00")
        )
        response = self.client.post(
            reverse("pos_cart_remise"), {"remise_id": remise.pk}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session["pos_remise_id"], remise.pk)
        self.assertContains(response, "Remise · Fidélité (10%)")
        self.client.post(
            reverse("pos_cart_discount"), {"extra_remise": "5"}
        )
        response = self.client.post(
            reverse("pos_checkout"),
            {
                "retrait_date": (timezone.localdate() + timedelta(days=2)).isoformat(),
                "retrait_heure": "18:00",
                "extra_remise": "5.00",
                "payment_amount": "0",
                "payment_mode": Paiement.Mode.ESPECES,
            },
        )
        self.assertEqual(response.status_code, 302)
        order = Commande.objects.get()
        self.assertEqual(order.montant_total, Decimal("22.00"))
        self.assertEqual(order.remise, remise)
        self.assertEqual(order.remise_montant, Decimal("3.00"))
        self.assertEqual(order.extra_remise, Decimal("5.00"))

    def test_catalog_remise_create_list_and_delete(self):
        response = self.client.post(
            reverse("remise_create"),
            {
                "nom": "Fidélité",
                "description": "Client fidèle",
                "pourcentage": "10",
            },
        )
        self.assertEqual(response.status_code, 302)
        remise = Remise.objects.get(nom="Fidélité")
        self.assertEqual(remise.pourcentage, Decimal("10.00"))
        response = self.client.get(reverse("catalog"), {"tab": "remises"})
        self.assertContains(response, "Fidélité")
        self.assertContains(response, "10%")
        response = self.client.post(
            reverse("remise_delete", args=[remise.pk])
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Remise.objects.filter(pk=remise.pk).exists())

    def test_cart_add_update_and_discount(self):
        self._select_customer()
        self._add_shirt()
        cart = self.client.session["pos_cart"]
        self.assertEqual(len(cart), 1)
        key = cart[0]["key"]

        self.client.post(
            reverse("pos_line_update", args=[key]),
            {"field": "quantity", "quantite": "2"},
        )
        self.client.post(
            reverse("pos_line_update", args=[key]),
            {
                "field": "details",
                "couleurs": ["Blanc", "Bleu"],
                "genre": "femme",
                "reserves": "Tache",
            },
        )
        self.client.post(reverse("pos_cart_discount"), {"extra_remise": "5"})
        cart = self.client.session["pos_cart"]
        self.assertEqual(cart[0]["quantite"], 2)
        self.assertEqual(cart[0]["couleurs"], ["Blanc", "Bleu"])
        self.assertEqual(cart[0]["genre"], "femme")
        self.assertEqual(cart[0]["reserves"], "Tache")
        self.assertEqual(self.client.session["pos_extra_remise"], "5.00")

        response = self.client.post(
            reverse("pos_cart_add"),
            {"article_id": self.jacket.pk, "prestation_id": self.pressing.pk},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.client.session["pos_cart"]), 2)

    def test_checkout_requires_customer(self):
        self._add_shirt()
        response = self.client.post(
            reverse("pos_checkout"),
            {
                "retrait_date": (timezone.localdate() + timedelta(days=2)).isoformat(),
                "retrait_heure": "18:00",
                "extra_remise": "0",
                "payment_amount": "0",
                "payment_mode": Paiement.Mode.ESPECES,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sélectionnez un client")
        self.assertEqual(Commande.objects.count(), 0)

    def test_checkout_creates_order_and_clears_cart(self):
        self._select_customer()
        self._add_shirt()
        response = self.client.post(
            reverse("pos_checkout"),
            {
                "retrait_date": (timezone.localdate() + timedelta(days=2)).isoformat(),
                "retrait_heure": "18:00",
                "urgence": "on",
                "notes": "Bouton manquant",
                "extra_remise": "0",
                "payment_amount": "5.00",
                "payment_mode": Paiement.Mode.ESPECES,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("done=", response["Location"])
        self.assertEqual(Commande.objects.count(), 1)
        order = Commande.objects.get()
        self.assertEqual(order.client, self.customer)
        self.assertEqual(order.montant_total, Decimal("15.00"))
        self.assertEqual(order.montant_paye, Decimal("5.00"))
        self.assertTrue(order.urgence)
        self.assertEqual(order.lignes.count(), 1)
        self.assertNotIn("pos_cart", self.client.session)
        self.assertEqual(self.client.session.get("pos_client_id"), None)
        done = self.client.get(response["Location"])
        self.assertContains(done, "Dépôt enregistré")
        self.assertContains(done, order.numero)
        self.assertContains(done, "Numéro d'affichage")
        self.assertContains(done, order.affichage_display)

    def test_pickup_pages_show_display_number_and_search_it(self):
        first = self.make_order()
        second = self.make_order()
        Commande.objects.filter(pk=first.pk).update(affichage=42)
        first.refresh_from_db()

        response = self.client.get(reverse("pickup_results"), {"q": "0042"})
        self.assertContains(response, first.numero)
        self.assertNotContains(response, second.numero)

        response = self.client.get(f"{reverse('pickup')}?order={first.pk}")
        self.assertContains(response, "pickup-display-number")
        self.assertContains(response, first.affichage_display)

    def test_pickup_scanned_retired_order_still_shows_info(self):
        order = self.make_order()
        pickup_order(order, mode=Paiement.Mode.ESPECES)
        response = self.client.get(f"{reverse('pickup')}?order={order.pk}")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "déjà été retirée")
        self.assertContains(response, order.affichage_display)
        self.assertContains(response, order.numero)

    def test_pickup_view_requires_balance_then_retires(self):
        order = self.make_order(
            payment_amount=Decimal("5.00"), payment_mode=Paiement.Mode.ESPECES
        )
        response = self.client.post(
            reverse("pickup_confirm", args=[order.pk]), {"mode": Paiement.Mode.ESPECES}
        )
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.RETIRE)
        self.assertEqual(order.montant_paye, Decimal("15.00"))

    def test_order_detail_and_htmx_advance(self):
        order = self.make_order()
        response = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, order.numero)
        line = order.lignes.get()
        response = self.client.post(
            reverse("order_advance_line", args=[order.pk, line.pk]),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        line.refresh_from_db()
        self.assertEqual(line.statut, CommandeLigne.Statut.LAVAGE)

    def test_catalogue_price_cell_updates_and_deletes(self):
        Tarif.objects.filter(article=self.shirt, prestation=self.pressing).delete()
        response = self.client.post(
            reverse("catalog_price_cell"),
            {"article": self.shirt.pk, "prestation": self.pressing.pk, "prix": "18,50"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "18,50")
        self.assertTrue(
            Tarif.objects.filter(
                article=self.shirt, prestation=self.pressing, prix=Decimal("18.50")
            ).exists()
        )
        response = self.client.post(
            reverse("catalog_price_cell"),
            {"article": self.shirt.pk, "prestation": self.pressing.pk, "prix": ""},
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Tarif.objects.filter(article=self.shirt, prestation=self.pressing).exists()
        )

    def test_order_payment_view_rejects_overpayment(self):
        order = self.make_order()
        response = self.client.post(
            reverse("order_add_payment", args=[order.pk]),
            {"amount": "99.00", "mode": Paiement.Mode.CARTE},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "dépasse")
        order.refresh_from_db()
        self.assertEqual(order.montant_paye, Decimal("0.00"))

    def test_cash_open_view_and_receipt_view(self):
        response = self.client.post(
            reverse("cash_open"), {"fond_caisse": "100", "operateur": "Test"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(CaisseSession.objects.filter(statut="ouverte").count(), 1)
        response = self.client.post(reverse("receipt_create"), {"debut": "200"})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(RecuCarnet.objects.filter(actif=True, debut=200).exists())


@override_settings(ALLOWED_HOSTS=["testserver", "localhost"])
class CatalogueEditTests(LaundryTestData):
    def test_prestation_can_be_edited(self):
        response = self.client.post(
            reverse("prestation_edit", args=[self.pressing.pk]),
            {"nom": "Nettoyage délicat", "description": "Textiles fragiles"},
        )
        self.assertEqual(response.status_code, 302)
        self.pressing.refresh_from_db()
        self.assertEqual(self.pressing.nom, "Nettoyage délicat")
        self.assertEqual(self.pressing.description, "Textiles fragiles")
        page = self.client.get(reverse("catalog"), {"tab": "prestations"})
        self.assertContains(page, "Modifier la prestation")
        self.assertContains(page, 'id="prestation-edit-nom"')

    def test_remise_can_be_edited(self):
        remise = Remise.objects.create(
            nom="Fidélité", description="Ancienne offre", pourcentage=Decimal("10.00")
        )
        response = self.client.post(
            reverse("remise_edit", args=[remise.pk]),
            {
                "nom": "Fidélité Plus",
                "description": "Nouvelle offre",
                "pourcentage": "12.50",
            },
        )
        self.assertEqual(response.status_code, 302)
        remise.refresh_from_db()
        self.assertEqual(remise.nom, "Fidélité Plus")
        self.assertEqual(remise.description, "Nouvelle offre")
        self.assertEqual(remise.pourcentage, Decimal("12.50"))
        page = self.client.get(reverse("catalog"), {"tab": "remises"})
        self.assertContains(page, "Modifier la remise")
        self.assertContains(page, 'id="remise-edit-nom"')
        self.assertContains(page, 'data-pourcentage="12.50"')

    def test_article_option_can_be_edited_without_losing_photo(self):
        option = ArticleOption.objects.create(
            article=self.shirt,
            nom="Manches longues",
            description="Coupe classique",
            image="/media/options/initial.png",
        )
        response = self.client.post(
            reverse("article_edit", args=[self.shirt.pk]),
            {
                "form_action": "edit_option",
                "option_id": option.pk,
                "nom": "Manches 3/4",
                "description": "Coupe retroussée",
            },
        )
        self.assertEqual(response.status_code, 302)
        option.refresh_from_db()
        self.assertEqual(option.nom, "Manches 3/4")
        self.assertEqual(option.description, "Coupe retroussée")
        self.assertEqual(option.image, "/media/options/initial.png")

        response = self.client.post(
            reverse("article_edit", args=[self.shirt.pk]),
            {
                "form_action": "edit_option",
                "option_id": option.pk,
                "nom": "Manches 3/4",
                "description": "Sans photo",
                "remove_photo": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        option.refresh_from_db()
        self.assertEqual(option.image, "")

        page = self.client.get(reverse("article_edit", args=[self.shirt.pk]))
        self.assertContains(page, 'id="option-edit-nom"')
        self.assertContains(page, 'id="option-nom"')
        self.assertContains(page, "Modifier l'option")

    def test_article_option_edit_rejects_duplicate_name(self):
        first = ArticleOption.objects.create(article=self.shirt, nom="Manches longues")
        second = ArticleOption.objects.create(article=self.shirt, nom="Col montant")
        response = self.client.post(
            reverse("article_edit", args=[self.shirt.pk]),
            {
                "form_action": "edit_option",
                "option_id": second.pk,
                "nom": "manches longues",
                "description": "Doublon",
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "existe déjà")
        second.refresh_from_db()
        self.assertEqual(second.nom, "Col montant")
        self.assertEqual(second.description, "")


@override_settings(ALLOWED_HOSTS=["testserver", "localhost"])
class PickupFlexibilityTests(LaundryTestData):
    def test_adjustment_records_actor_and_caps_at_remaining(self):
        order = self.make_order(
            payment_amount=Decimal("5.00"), payment_mode=Paiement.Mode.ESPECES
        )
        adjustment = apply_pickup_adjustment(
            order, Decimal("4.00"), user=self.owner
        )
        order.refresh_from_db()
        self.assertEqual(order.montant_total, Decimal("11.00"))
        self.assertEqual(order.montant_ajustement, Decimal("4.00"))
        self.assertEqual(order.reste_a_payer, Decimal("6.00"))
        self.assertEqual(order.sous_total, Decimal("15.00"))
        self.assertEqual(adjustment.utilisateur, self.owner)
        self.assertEqual(adjustment.utilisateur_nom, "owner")
        self.assertIsNotNone(adjustment.date_ajustement)

        with self.assertRaises(ValidationError):
            apply_pickup_adjustment(order, Decimal("7.00"), user=self.owner)
        order.refresh_from_db()
        self.assertEqual(order.montant_total, Decimal("11.00"))
        self.assertEqual(AjustementRetrait.objects.count(), 1)

        request = RequestFactory().get("/", HTTP_HOST="localhost")
        html = render_to_string(
            "partials/ticket.html",
            {"order": order, "request": request, "print_only": True},
        )
        self.assertIn("Ajustement au retrait", html)
        self.assertIn("-4,00 DH", html)

    def test_order_page_adjustment_is_attributed_and_visible(self):
        order = self.make_order(
            payment_amount=Decimal("5.00"), payment_mode=Paiement.Mode.ESPECES
        )
        response = self.client.post(
            reverse("order_add_adjustment", args=[order.pk]),
            {"montant": "4"},
        )
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.montant_total, Decimal("11.00"))
        self.assertEqual(order.montant_ajustement, Decimal("4.00"))
        page = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertContains(page, "Ajustement au retrait")
        self.assertContains(page, "par owner")

    def test_pickup_view_can_deliver_partial_articles_and_take_partial_payment(self):
        order = self.make_order(
            cart_lines=[self.line(), self.line(prestation=self.washing)]
        )
        mark_order_ready(order)
        lines = list(order.lignes.order_by("pk"))
        response = self.client.post(
            reverse("pickup_confirm", args=[order.pk]),
            {
                "selection_submitted": "1",
                "line_ids": [str(lines[0].pk)],
                "payment_amount": "5.00",
                "mode": Paiement.Mode.ESPECES,
            },
        )
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        lines[0].refresh_from_db()
        lines[1].refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.PARTIEL)
        self.assertEqual(order.montant_paye, Decimal("5.00"))
        self.assertEqual(lines[0].statut, CommandeLigne.Statut.RETIRE)
        self.assertEqual(lines[1].statut, CommandeLigne.Statut.PRET)
        results = self.client.get(reverse("pickup_results"))
        self.assertContains(results, order.numero)

        response = self.client.post(
            reverse("pickup_confirm", args=[order.pk]),
            {
                "selection_submitted": "1",
                "line_ids": [str(lines[1].pk)],
                "payment_amount": "20.00",
                "mode": Paiement.Mode.ESPECES,
            },
        )
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.RETIRE)
        self.assertEqual(order.montant_paye, Decimal("25.00"))
        self.assertFalse(
            order.lignes.exclude(statut=CommandeLigne.Statut.RETIRE).exists()
        )

    def test_selected_articles_must_be_ready(self):
        order = self.make_order(
            cart_lines=[self.line(), self.line(prestation=self.washing)]
        )
        line = order.lignes.first()
        with self.assertRaisesMessage(ValidationError, "Seuls les articles prêts"):
            pickup_order(
                order,
                line_ids=[line.pk],
                payment_amount=order.reste_a_payer,
            )

    def test_passage_client_must_pay_in_full(self):
        order = self.make_order(client=self.walkin)
        mark_order_ready(order)
        line = order.lignes.get()
        with self.assertRaisesMessage(ValidationError, "client de passage"):
            pickup_order(
                order,
                mode=Paiement.Mode.ESPECES,
                line_ids=[line.pk],
                payment_amount=Decimal("5.00"),
            )
        order.refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.PRET)
        self.assertEqual(order.montant_paye, Decimal("0.00"))

    def test_regular_client_keeps_balance_after_retirement_and_can_recover(self):
        order = self.make_order()
        mark_order_ready(order)
        line = order.lignes.get()
        pickup_order(
            order,
            mode=Paiement.Mode.ESPECES,
            line_ids=[line.pk],
            payment_amount=Decimal("5.00"),
        )
        order.refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.RETIRE)
        self.assertEqual(order.reste_a_payer, Decimal("10.00"))

        client_page = self.client.get(
            reverse("client_detail", args=[self.customer.pk])
        )
        self.assertContains(client_page, "10,00 DH")
        page = self.client.get(reverse("order_detail", args=[order.pk]))
        self.assertContains(page, "Reste à recouvrer sur le compte de")
        self.assertContains(page, "Ajustement au retrait")
        self.assertContains(page, 'name="amount"')

        response = self.client.post(
            reverse("order_add_adjustment", args=[order.pk]),
            {"montant": "2"},
        )
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.montant_total, Decimal("13.00"))
        self.assertEqual(order.montant_ajustement, Decimal("2.00"))
        self.assertEqual(order.reste_a_payer, Decimal("8.00"))

        response = self.client.post(
            reverse("order_add_payment", args=[order.pk]),
            {"amount": "8", "mode": Paiement.Mode.ESPECES},
        )
        self.assertEqual(response.status_code, 302)
        order.refresh_from_db()
        self.assertEqual(order.montant_paye, Decimal("13.00"))
        self.assertEqual(order.reste_a_payer, Decimal("0.00"))

    def test_partial_pickup_does_not_restore_lines_or_allow_cancellation(self):
        order = self.make_order(
            cart_lines=[self.line(), self.line(prestation=self.washing)]
        )
        mark_order_ready(order)
        lines = list(order.lignes.order_by("pk"))
        pickup_order(
            order,
            line_ids=[lines[0].pk],
            payment_amount=Decimal("0.00"),
        )
        order.refresh_from_db()
        lines[0].refresh_from_db()
        lines[1].refresh_from_db()
        self.assertEqual(order.statut, Commande.Statut.PARTIEL)
        self.assertEqual(order.montant_paye, Decimal("0.00"))
        self.assertEqual(lines[0].statut, CommandeLigne.Statut.RETIRE)

        mark_order_ready(order)
        lines[0].refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(lines[0].statut, CommandeLigne.Statut.RETIRE)
        self.assertEqual(order.statut, Commande.Statut.PARTIEL)
        with self.assertRaises(ValidationError):
            cancel_order(order)
