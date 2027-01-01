from django.contrib import admin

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
    Paiement,
    Prestation,
    RecuCarnet,
    Remise,
    Tarif,
)


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("nom", "telephone", "type", "numero_recu", "created_at")
    search_fields = ("nom", "telephone", "email", "numero_recu")
    list_filter = ("type",)


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ("nom", "description")
    search_fields = ("nom",)


@admin.register(ArticleOption)
class ArticleOptionAdmin(admin.ModelAdmin):
    list_display = ("nom", "article")
    list_filter = ("article",)


@admin.register(Prestation)
class PrestationAdmin(admin.ModelAdmin):
    list_display = ("nom", "description")
    search_fields = ("nom",)


@admin.register(Tarif)
class TarifAdmin(admin.ModelAdmin):
    list_display = ("article", "prestation", "prix")
    list_filter = ("prestation",)
    search_fields = ("article__nom", "prestation__nom")


@admin.register(Remise)
class RemiseAdmin(admin.ModelAdmin):
    list_display = ("nom", "pourcentage", "description")
    search_fields = ("nom", "description")


class CommandeLigneInline(admin.TabularInline):
    model = CommandeLigne
    extra = 0
    readonly_fields = ("prix_unitaire", "quantite", "genre", "couleur", "reserves")


@admin.register(Commande)
class CommandeAdmin(admin.ModelAdmin):
    list_display = ("affichage", "numero", "client", "statut", "urgence", "montant_total", "montant_paye", "date_retrait_prevue")
    list_filter = ("statut", "urgence")
    search_fields = ("affichage", "numero", "client__nom", "client__telephone")
    readonly_fields = (
        "affichage",
        "numero",
        "montant_ajustement",
        "montant_total",
        "montant_paye",
        "tracking_uuid",
    )
    inlines = [CommandeLigneInline]


@admin.register(CommandeLigne)
class CommandeLigneAdmin(admin.ModelAdmin):
    list_display = ("commande", "article", "prestation", "genre", "quantite", "prix_unitaire", "statut")
    list_filter = ("statut", "prestation")
    search_fields = ("commande__numero", "article__nom")


@admin.register(Paiement)
class PaiementAdmin(admin.ModelAdmin):
    list_display = ("commande", "montant", "mode", "date_paiement")
    list_filter = ("mode",)
    search_fields = ("commande__numero",)


@admin.register(AjustementRetrait)
class AjustementRetraitAdmin(admin.ModelAdmin):
    list_display = ("commande", "montant", "utilisateur_nom", "date_ajustement")
    search_fields = ("commande__numero", "utilisateur_nom")


@admin.register(CaisseSession)
class CaisseSessionAdmin(admin.ModelAdmin):
    list_display = ("date_ouverture", "operateur", "fond_caisse", "statut", "total_theorique", "total_reel")
    list_filter = ("statut",)


@admin.register(Depense)
class DepenseAdmin(admin.ModelAdmin):
    list_display = ("motif", "montant", "caisse_session", "date_depense")


@admin.register(RecuCarnet)
class RecuCarnetAdmin(admin.ModelAdmin):
    list_display = ("debut", "fin", "prochain", "actif", "created_at")
    list_filter = ("actif",)


@admin.register(CouleurPersonnalisee)
class CouleurPersonnaliseeAdmin(admin.ModelAdmin):
    list_display = ("nom", "hex")


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "cible", "user", "created_at")
    search_fields = ("action", "cible")
    readonly_fields = ("action", "cible", "details", "user", "created_at")
