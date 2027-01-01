from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health, name="health"),
    path("login/", views.AppLoginView.as_view(), name="login"),
    path("logout/", views.AppLogoutView.as_view(), name="logout"),
    path("password/", views.AppPasswordChangeView.as_view(), name="password_change"),

    # Point of sale (default landing page)
    path("", views.pos_deposit, name="pos"),
    path("pos/clients/search/", views.pos_client_search, name="pos_client_search"),
    path("pos/clients/<int:client_id>/select/", views.pos_client_select, name="pos_client_select"),
    path("pos/clients/clear/", views.pos_client_clear, name="pos_client_clear"),
    path("pos/clients/walkin/", views.pos_client_walkin, name="pos_client_walkin"),
    path("pos/clients/new/", views.pos_client_create, name="pos_client_create"),
    path("pos/cart/add/", views.pos_cart_add, name="pos_cart_add"),
    path("pos/cart/line/<str:key>/update/", views.pos_line_update, name="pos_line_update"),
    path("pos/cart/line/<str:key>/remove/", views.pos_line_remove, name="pos_line_remove"),
    path("pos/cart/clear/", views.pos_cart_clear, name="pos_cart_clear"),
    path("pos/cart/discount/", views.pos_cart_discount, name="pos_cart_discount"),
    path("pos/cart/remise/", views.pos_cart_remise, name="pos_cart_remise"),
    path("pos/checkout/", views.pos_checkout, name="pos_checkout"),
    path(
        "pos/articles/<int:article_id>/choose/",
        views.pos_article_choose,
        name="pos_article_choose",
    ),
    path("pos/articles/add/", views.pos_article_add, name="pos_article_add"),

    # Pickup
    path("pickup/", views.pickup_view, name="pickup"),
    path("pickup/results/", views.pickup_results, name="pickup_results"),
    path("pickup/<uuid:pk>/detail/", views.pickup_detail, name="pickup_detail"),
    path("pickup/<uuid:pk>/confirm/", views.pickup_confirm, name="pickup_confirm"),

    # Operations
    path("dashboard/", views.dashboard, name="dashboard"),
    path("orders/", views.orders_view, name="orders"),
    path("orders/<uuid:pk>/", views.order_detail, name="order_detail"),
    path(
        "orders/<uuid:pk>/lines/<int:line_id>/advance/",
        views.order_advance_line,
        name="order_advance_line",
    ),
    path("orders/<uuid:pk>/ready/", views.order_mark_ready, name="order_mark_ready"),
    path("orders/<uuid:pk>/cancel/", views.order_cancel, name="order_cancel"),
    path("orders/<uuid:pk>/pay/", views.order_add_payment, name="order_add_payment"),
    path(
        "orders/<uuid:pk>/adjustment/",
        views.order_add_adjustment,
        name="order_add_adjustment",
    ),

    # Clients
    path("clients/", views.clients_view, name="clients"),
    path("clients/new/", views.client_create, name="client_create"),
    path("clients/<int:pk>/", views.client_detail, name="client_detail"),
    path("clients/<int:pk>/edit/", views.client_edit, name="client_edit"),

    # Catalogue
    path("catalog/", views.catalog_view, name="catalog"),
    path("catalog/price-cell/", views.catalog_price_cell, name="catalog_price_cell"),
    path("catalog/articles/new/", views.article_create, name="article_create"),
    path("catalog/articles/<int:pk>/edit/", views.article_edit, name="article_edit"),
    path("catalog/articles/<int:pk>/delete/", views.article_delete, name="article_delete"),
    path("catalog/prestations/new/", views.prestation_create, name="prestation_create"),
    path(
        "catalog/prestations/<int:pk>/edit/",
        views.prestation_edit,
        name="prestation_edit",
    ),
    path(
        "catalog/prestations/<int:pk>/delete/",
        views.prestation_delete,
        name="prestation_delete",
    ),
    path("catalog/colors/new/", views.color_create, name="color_create"),
    path("catalog/colors/<int:pk>/delete/", views.color_delete, name="color_delete"),
    path("catalog/remises/new/", views.remise_create, name="remise_create"),
    path("catalog/remises/<int:pk>/edit/", views.remise_edit, name="remise_edit"),
    path("catalog/remises/<int:pk>/delete/", views.remise_delete, name="remise_delete"),
    path("catalog/export/csv/", views.catalog_export_csv, name="catalog_export_csv"),
    path("catalog/export/print/", views.catalog_print, name="catalog_print"),

    # Cash and receipt books
    path("cash/", views.cash_index, name="cash"),
    path("cash/open/", views.cash_open, name="cash_open"),
    path("cash/expense/", views.cash_expense, name="cash_expense"),
    path("cash/close/", views.cash_close, name="cash_close"),
    path("cash/receipts/new/", views.receipt_create, name="receipt_create"),
    path("cash/receipts/<int:pk>/activate/", views.receipt_activate, name="receipt_activate"),

    # Public tracking (no authentication)
    path("suivi/<uuid:tracking_uuid>/", views.tracking, name="tracking"),
]
