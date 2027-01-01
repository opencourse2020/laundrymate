from __future__ import annotations

import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Client(models.Model):
    class Type(models.TextChoices):
        PARTICULIER = "particulier", "Particulier"
        PROFESSIONNEL = "professionnel", "Professionnel"
        PASSAGE = "passage", "Passage"

    nom = models.CharField("nom", max_length=160, blank=True)
    telephone = models.CharField("téléphone", max_length=40, blank=True)
    email = models.EmailField("e-mail", blank=True)
    adresse = models.CharField("adresse", max_length=255, blank=True)
    type = models.CharField("type", max_length=20, choices=Type.choices, default=Type.PARTICULIER)
    notes = models.TextField("notes", blank=True)
    numero_recu = models.CharField("numéro de reçu", max_length=10, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom", "id"]
        indexes = [models.Index(fields=["telephone"]), models.Index(fields=["nom"])]

    def __str__(self) -> str:
        return self.display_name

    @property
    def display_name(self) -> str:
        if self.nom:
            return self.nom
        if self.numero_recu:
            return f"Passage n° {self.numero_recu}"
        return "Client de passage"

    @property
    def is_passage(self) -> bool:
        return self.type == self.Type.PASSAGE

    @property
    def type_css(self) -> str:
        return "badge-violet" if self.type == self.Type.PROFESSIONNEL else "badge-slate"


class Prestation(models.Model):
    nom = models.CharField("nom", max_length=120, unique=True)
    description = models.CharField("description", max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self) -> str:
        return self.nom


class Article(models.Model):
    nom = models.CharField("nom", max_length=120, unique=True)
    description = models.CharField("description", max_length=255, blank=True)
    image = models.CharField(
        "image",
        max_length=500,
        blank=True,
        help_text="Chemin local ou URL de la photo de l'article.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self) -> str:
        return self.nom


class ArticleOption(models.Model):
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name="options")
    nom = models.CharField("nom", max_length=120)
    description = models.CharField("description", max_length=255, blank=True)
    image = models.CharField("image", max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]
        constraints = [
            models.UniqueConstraint(fields=["article", "nom"], name="unique_article_option")
        ]

    def __str__(self) -> str:
        return f"{self.article} — {self.nom}"


class Tarif(models.Model):
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name="tarifs")
    prestation = models.ForeignKey(Prestation, on_delete=models.CASCADE, related_name="tarifs")
    prix = models.DecimalField("prix", max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["article__nom", "prestation__nom"]
        constraints = [
            models.UniqueConstraint(fields=["article", "prestation"], name="unique_tarif"),
            models.CheckConstraint(condition=models.Q(prix__gte=0), name="tarif_prix_positif"),
        ]

    def __str__(self) -> str:
        return f"{self.article} · {self.prestation} — {self.prix}"


class Remise(models.Model):
    nom = models.CharField("nom", max_length=80, unique=True)
    description = models.CharField("description", max_length=255, blank=True)
    pourcentage = models.DecimalField(
        "pourcentage",
        max_digits=5,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(Decimal("100"))],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(pourcentage__gt=0, pourcentage__lte=100),
                name="remise_pourcentage_valide",
            )
        ]

    def __str__(self) -> str:
        return f"{self.nom} ({self.pourcentage}%)"


class Commande(models.Model):
    class Statut(models.TextChoices):
        RECU = "recu", "Reçu"
        PRODUCTION = "production", "En production"
        PRET = "pret", "Prêt"
        PARTIEL = "partiel", "Partiellement retiré"
        RETIRE = "retire", "Retiré"
        ANNULE = "annule", "Annulé"

    STATUTS_AFFICHAGE_ACTIFS = (Statut.RECU, Statut.PRODUCTION, Statut.PRET, Statut.PARTIEL)

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tracking_uuid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    numero = models.CharField("numéro", max_length=32, unique=True)
    affichage = models.PositiveIntegerField(
        "numéro d'affichage",
        null=True,
        blank=True,
        validators=[MaxValueValidator(9999)],
        help_text="Numéro à 4 chiffres affiché sur les articles de la commande.",
    )
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="commandes")
    date_depot = models.DateTimeField("date de dépôt", auto_now_add=True)
    date_retrait_prevue = models.DateTimeField("retrait prévu")
    statut = models.CharField("statut", max_length=20, choices=Statut.choices, default=Statut.RECU)
    urgence = models.BooleanField("urgent", default=False)
    notes = models.TextField("notes", blank=True)
    remise = models.ForeignKey(
        "Remise",
        verbose_name="remise",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="commandes",
    )
    remise_nom = models.CharField("libellé remise", max_length=80, blank=True)
    remise_pourcentage = models.DecimalField(
        "pourcentage remise", max_digits=5, decimal_places=2, default=0
    )
    remise_montant = models.DecimalField(
        "montant remise", max_digits=10, decimal_places=2, default=0
    )
    extra_remise = models.DecimalField(
        "extra-remise", max_digits=10, decimal_places=2, default=0
    )
    montant_ajustement = models.DecimalField(
        "ajustement au retrait", max_digits=10, decimal_places=2, default=0
    )
    montant_total = models.DecimalField("montant total", max_digits=10, decimal_places=2, default=0)
    montant_paye = models.DecimalField("montant payé", max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ["-date_depot"]
        indexes = [
            models.Index(fields=["statut"]),
            models.Index(fields=["numero"]),
            models.Index(fields=["date_retrait_prevue"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(extra_remise__gte=0),
                name="commande_extra_remise_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(remise_pourcentage__gte=0, remise_pourcentage__lte=100),
                name="commande_remise_pourcentage_valide",
            ),
            models.CheckConstraint(
                condition=models.Q(remise_montant__gte=0),
                name="commande_remise_montant_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(montant_ajustement__gte=0),
                name="commande_ajustement_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(montant_total__gte=0), name="commande_total_positif"
            ),
            models.CheckConstraint(
                condition=models.Q(montant_paye__gte=0), name="commande_paye_positif"
            ),
            models.UniqueConstraint(
                fields=["affichage"],
                condition=models.Q(
                    affichage__isnull=False,
                    statut__in=["recu", "production", "pret", "partiel"],
                ),
                name="unique_commande_affichage_actif",
            ),
        ]

    def __str__(self) -> str:
        return self.numero

    def get_absolute_url(self) -> str:
        return reverse("order_detail", args=[self.pk])

    @property
    def reste_a_payer(self):
        return max(self.montant_total - self.montant_paye, 0)

    @property
    def sous_total(self):
        return (
            self.montant_total
            + self.extra_remise
            + self.remise_montant
            + self.montant_ajustement
        )

    @property
    def est_retire(self) -> bool:
        return self.statut == self.Statut.RETIRE

    @property
    def est_annule(self) -> bool:
        return self.statut == self.Statut.ANNULE

    @property
    def est_actif(self) -> bool:
        return self.statut in {
            self.Statut.RECU,
            self.Statut.PRODUCTION,
            self.Statut.PRET,
            self.Statut.PARTIEL,
        }

    @property
    def est_partiel(self) -> bool:
        return self.statut == self.Statut.PARTIEL

    @property
    def a_des_lignes_retirees(self) -> bool:
        return self.lignes.filter(statut=CommandeLigne.Statut.RETIRE).exists()

    @property
    def a_des_lignes_a_preparer(self) -> bool:
        return self.lignes.exclude(
            statut__in=[CommandeLigne.Statut.PRET, CommandeLigne.Statut.RETIRE]
        ).exists()

    @property
    def affichage_display(self) -> str:
        if self.affichage is None:
            return "—"
        return f"{self.affichage:04d}"

    @property
    def est_en_retard(self) -> bool:
        if self.statut not in {
            self.Statut.RECU,
            self.Statut.PRODUCTION,
            self.Statut.PRET,
            self.Statut.PARTIEL,
        }:
            return False
        return self.date_retrait_prevue < timezone.now() and self.statut != self.Statut.PRET

    @property
    def est_pret(self) -> bool:
        return self.statut == self.Statut.PRET

    @property
    def statut_css(self) -> str:
        return {
            self.Statut.RECU: "badge-slate",
            self.Statut.PRODUCTION: "badge-blue",
            self.Statut.PRET: "badge-emerald",
            self.Statut.PARTIEL: "badge-violet",
            self.Statut.RETIRE: "badge-slate-strong",
            self.Statut.ANNULE: "badge-rose",
        }.get(self.statut, "badge-slate")

    @property
    def lignes_prettes(self) -> int:
        return sum(
            1 for line in self.lignes.all() if line.statut == CommandeLigne.Statut.PRET
        )

    @property
    def lignes_total(self) -> int:
        return len(self.lignes.all())

    @property
    def lignes_restantes(self) -> int:
        return sum(
            1 for line in self.lignes.all() if line.statut != CommandeLigne.Statut.RETIRE
        )

    @property
    def progression(self) -> int:
        total = self.lignes_total
        if not total:
            return 0
        return int(round(self.lignes_prettes / total * 100))


class CommandeLigne(models.Model):
    class Statut(models.TextChoices):
        RECU = "recu", "Reçu"
        LAVAGE = "lavage", "Lavage"
        REPASSAGE = "repassage", "Repassage"
        PRET = "pret", "Prêt"
        RETIRE = "retire", "Retiré"

    ETAPES = [Statut.RECU, Statut.LAVAGE, Statut.REPASSAGE, Statut.PRET]

    class Genre(models.TextChoices):
        HOMME = "homme", "Homme"
        FEMME = "femme", "Femme"
        GARCON = "garcon", "Garçon"
        FILLE = "fille", "Fille"

    commande = models.ForeignKey(Commande, on_delete=models.CASCADE, related_name="lignes")
    article = models.ForeignKey(Article, on_delete=models.PROTECT, related_name="lignes")
    article_option = models.ForeignKey(
        ArticleOption, on_delete=models.SET_NULL, null=True, blank=True, related_name="lignes"
    )
    article_option_nom = models.CharField("option", max_length=120, blank=True)
    genre = models.CharField(
        "genre / âge", max_length=12, choices=Genre.choices, blank=True, default=""
    )
    prestation = models.ForeignKey(Prestation, on_delete=models.PROTECT, related_name="lignes")
    prix_unitaire = models.DecimalField("prix unitaire", max_digits=10, decimal_places=2)
    quantite = models.PositiveIntegerField("quantité", default=1)
    reserves = models.CharField("réserves", max_length=255, blank=True)
    couleur = models.CharField("couleurs", max_length=255, blank=True)
    statut = models.CharField("statut", max_length=20, choices=Statut.choices, default=Statut.RECU)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantite__gt=0), name="ligne_quantite_positive"),
            models.CheckConstraint(condition=models.Q(prix_unitaire__gte=0), name="ligne_prix_positif"),
        ]

    def __str__(self) -> str:
        return f"{self.quantite}x {self.article}"

    @property
    def total(self):
        return self.prix_unitaire * self.quantite

    @property
    def statut_css(self) -> str:
        return {
            self.Statut.RECU: "badge-slate",
            self.Statut.LAVAGE: "badge-cyan",
            self.Statut.REPASSAGE: "badge-amber",
            self.Statut.PRET: "badge-emerald",
            self.Statut.RETIRE: "badge-slate-strong",
        }.get(self.statut, "badge-slate")

    @property
    def step_index(self) -> int:
        try:
            return self.ETAPES.index(self.statut)
        except ValueError:
            return len(self.ETAPES) - 1

    @property
    def peut_avancer(self) -> bool:
        return self.statut in {self.Statut.RECU, self.Statut.LAVAGE, self.Statut.REPASSAGE}

    @property
    def prochaine_etape(self) -> str:
        index = self.step_index
        return self.ETAPES[min(index + 1, len(self.ETAPES) - 1)]


class Paiement(models.Model):
    class Mode(models.TextChoices):
        ESPECES = "especes", "Espèces"
        CARTE = "carte", "Carte bancaire"
        CHEQUE = "cheque", "Chèque"
        VIREMENT = "virement", "Virement"
        MOBILE = "mobile", "Paiement mobile"

    commande = models.ForeignKey(Commande, on_delete=models.CASCADE, related_name="paiements")
    montant = models.DecimalField("montant", max_digits=10, decimal_places=2)
    mode = models.CharField("mode", max_length=20, choices=Mode.choices, default=Mode.ESPECES)
    date_paiement = models.DateTimeField(auto_now_add=True)
    caisse_session = models.ForeignKey(
        "CaisseSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="paiements"
    )

    class Meta:
        ordering = ["-date_paiement"]
        constraints = [
            models.CheckConstraint(condition=models.Q(montant__gt=0), name="paiement_montant_positif")
        ]

    def __str__(self) -> str:
        return f"{self.commande} · {self.montant}"


class AjustementRetrait(models.Model):
    commande = models.ForeignKey(
        Commande, on_delete=models.CASCADE, related_name="ajustements_retrait"
    )
    montant = models.DecimalField("montant de la remise", max_digits=10, decimal_places=2)
    utilisateur = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ajustements_retrait",
    )
    utilisateur_nom = models.CharField("utilisateur", max_length=150)
    date_ajustement = models.DateTimeField("date de l'ajustement", auto_now_add=True)

    class Meta:
        ordering = ["-date_ajustement"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(montant__gt=0),
                name="ajustement_retrait_montant_positif",
            )
        ]

    def __str__(self) -> str:
        return f"{self.commande} · ajustement {self.montant}"


class CaisseSession(models.Model):
    class Statut(models.TextChoices):
        OUVERTE = "ouverte", "Ouverte"
        CLOTUREE = "cloturee", "Clôturée"

    fond_caisse = models.DecimalField("fond de caisse", max_digits=10, decimal_places=2, default=0)
    operateur = models.CharField("opérateur", max_length=120)
    date_ouverture = models.DateTimeField(default=timezone.now)
    date_cloture = models.DateTimeField(null=True, blank=True)
    total_theorique = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    total_reel = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    ecart = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    statut = models.CharField(max_length=20, choices=Statut.choices, default=Statut.OUVERTE)

    class Meta:
        ordering = ["-date_ouverture"]
        constraints = [
            models.UniqueConstraint(
                fields=["statut"],
                condition=models.Q(statut="ouverte"),
                name="single_open_caisse",
            )
        ]

    def __str__(self) -> str:
        return f"Caisse du {timezone.localtime(self.date_ouverture):%d/%m/%Y %H:%M}"

    @property
    def total_especes(self):
        return sum(
            (p.montant for p in self.paiements.all() if p.mode == Paiement.Mode.ESPECES),
            start=Decimal("0.00"),
        )

    @property
    def total_depenses(self):
        if hasattr(self, "depenses_total"):
            return self.depenses_total or Decimal("0.00")
        return sum((d.montant for d in self.depenses.all()), start=Decimal("0.00"))

    @property
    def total_theorique_calcule(self):
        return self.fond_caisse + self.total_especes - self.total_depenses


class Depense(models.Model):
    caisse_session = models.ForeignKey(CaisseSession, on_delete=models.CASCADE, related_name="depenses")
    montant = models.DecimalField("montant", max_digits=10, decimal_places=2)
    motif = models.CharField("motif", max_length=255)
    date_depense = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date_depense"]
        constraints = [
            models.CheckConstraint(condition=models.Q(montant__gt=0), name="depense_montant_positif")
        ]

    def __str__(self) -> str:
        return f"{self.motif} · {self.montant}"


class RecuCarnet(models.Model):
    debut = models.PositiveIntegerField("début")
    fin = models.PositiveIntegerField("fin")
    prochain = models.PositiveIntegerField("prochain")
    actif = models.BooleanField("actif", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(fin__gte=models.F("debut")), name="carnet_fin_apres_debut")
        ]

    def __str__(self) -> str:
        return f"{self.debut:04d} → {self.fin:04d}"

    @property
    def restants(self) -> int:
        return max(self.fin - self.prochain + 1, 0)

    @property
    def utilise(self) -> int:
        return min(max(self.prochain - self.debut, 0), self.fin - self.debut + 1)

    @property
    def total(self) -> int:
        return self.fin - self.debut + 1

    @property
    def pourcentage(self) -> float:
        if not self.total:
            return 0
        return min(100, round(self.utilise / self.total * 100, 1))

    @property
    def epuise(self) -> bool:
        return self.prochain > self.fin

    @property
    def statut_libelle(self) -> str:
        if self.actif:
            return "Actif"
        if self.epuise:
            return "Épuisé"
        return "Inactif"


class CouleurPersonnalisee(models.Model):
    nom = models.CharField("nom", max_length=40, unique=True)
    hex = models.CharField(
        "teinte",
        max_length=7,
        default="#808080",
        validators=[RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Couleur hexadécimale invalide.")],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self) -> str:
        return self.nom


class OrderCounter(models.Model):
    key = models.CharField(max_length=16, unique=True)
    value = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"{self.key} → {self.value}"


class AuditLog(models.Model):
    action = models.CharField(max_length=80)
    cible = models.CharField(max_length=120, blank=True)
    details = models.JSONField(default=dict, blank=True)
    user = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_entries"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.action
