from __future__ import annotations

import base64
import io
from decimal import Decimal, InvalidOperation
import qrcode
from django import template
from django.conf import settings
from django.urls import reverse
from django.utils.formats import number_format
from django.utils.html import format_html

register = template.Library()


@register.filter
def money(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        amount = Decimal("0")
    formatted = number_format(
        amount, decimal_pos=2, use_l10n=True, force_grouping=True
    )
    return f"{formatted} MAD"


@register.filter
def minus_money(value):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        amount = Decimal("0")
    return money(-amount)


@register.filter
def sous_total(order):
    try:
        return order.montant_total + order.remise
    except (AttributeError, TypeError):
        return 0


@register.simple_tag(takes_context=True)
def qr_svg(context, order):
    request = context.get("request")
    path = reverse("tracking", args=[order.tracking_uuid])
    if settings.SITE_BASE_URL:
        target = f"{settings.SITE_BASE_URL}{path}"
    elif request is not None:
        target = request.build_absolute_uri(path)
    else:
        target = path
    image = qrcode.make(target, box_size=5, border=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return format_html(
        '<img class="ticket-qr" src="data:image/png;base64,{}" alt="QR code de suivi de la commande">',
        encoded,
    )


@register.simple_tag(takes_context=True)
def tracking_link(context, order):
    request = context.get("request")
    path = reverse("tracking", args=[order.tracking_uuid])
    if settings.SITE_BASE_URL:
        return f"{settings.SITE_BASE_URL}{path}"
    if request is not None:
        return request.build_absolute_uri(path)
    return path
