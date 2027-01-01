from django.conf import settings
from django.utils import timezone

from .models import Commande

POS_VIEW_NAMES = {"pos", "pos_client_search", "pos_client_select", "pos_client_clear",
                  "pos_client_walkin", "pos_client_create", "pos_cart_add", "pos_line_update",
                  "pos_line_remove", "pos_cart_clear", "pos_cart_discount", "pos_checkout",
                  "pos_cart_remise", "pos_article_choose", "pos_article_add",
                  "pickup", "pickup_results", "pickup_detail", "pickup_confirm"}
ORDERS_VIEW_NAMES = {"orders", "order_detail", "order_advance_line", "order_mark_ready",
                     "order_cancel", "order_add_payment", "order_add_adjustment"}
CLIENTS_VIEW_NAMES = {"clients", "client_detail", "client_create", "client_edit"}
CASH_VIEW_NAMES = {"cash", "cash_open", "cash_expense", "cash_close", "receipt_create",
                   "receipt_activate"}
CATALOG_VIEW_NAMES = {"catalog", "catalog_price_cell", "article_create", "article_edit",
                      "article_delete", "prestation_create", "prestation_edit",
                      "prestation_delete", "color_create", "color_delete",
                      "remise_create", "remise_edit", "remise_delete",
                      "catalog_export_csv", "catalog_print"}


def app_shell(request):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated or not user.is_staff:
        return {
            "site_name": settings.SITE_NAME,
            "site_tagline": settings.SITE_TAGLINE,
            "app_name": settings.APP_NAME,
        }

    now = timezone.now()
    match = getattr(request, "resolver_match", None)
    url_name = getattr(match, "url_name", "") or ""
    if url_name in POS_VIEW_NAMES:
        active_section = "pos"
    elif url_name == "dashboard":
        active_section = "dashboard"
    elif url_name in ORDERS_VIEW_NAMES:
        active_section = "orders"
    elif url_name in CLIENTS_VIEW_NAMES:
        active_section = "clients"
    elif url_name in CASH_VIEW_NAMES:
        active_section = "cash"
    elif url_name in CATALOG_VIEW_NAMES:
        active_section = "catalog"
    elif url_name:
        active_section = ""
    else:
        active_section = ""
    active = Commande.objects.filter(
        statut__in=[
            Commande.Statut.RECU,
            Commande.Statut.PRODUCTION,
            Commande.Statut.PRET,
        ]
    )
    return {
        "site_name": settings.SITE_NAME,
        "site_tagline": settings.SITE_TAGLINE,
        "app_name": settings.APP_NAME,
        "nav_urgent_count": active.filter(urgence=True)
        .exclude(statut=Commande.Statut.PRET)
        .count(),
        "nav_late_count": active.filter(date_retrait_prevue__lt=now)
        .exclude(statut=Commande.Statut.PRET)
        .count(),
        "today": now,
        "active_section": active_section,
        "time_zone_name": settings.TIME_ZONE,
    }
