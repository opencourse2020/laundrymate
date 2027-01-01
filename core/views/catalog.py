from __future__ import annotations

import csv

from django.contrib import messages
from django.db.models import ProtectedError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import escape_uri_path

from ..forms import (
    ArticleForm,
    ColorForm,
    OptionEditForm,
    OptionForm,
    PrestationEditForm,
    PrestationForm,
    PriceCellForm,
    RemiseEditForm,
    RemiseForm,
    save_uploaded_image,
)
from ..models import (
    Article,
    ArticleOption,
    CouleurPersonnalisee,
    Prestation,
    Remise,
    Tarif,
)


def _matrix_rows(prestations=None):
    prestations = list(prestations if prestations is not None else Prestation.objects.all())
    articles = list(Article.objects.all())
    tarifs = {
        (tarif.article_id, tarif.prestation_id): tarif.prix
        for tarif in Tarif.objects.all()
    }
    rows = []
    for article in articles:
        rows.append(
            {
                "article": article,
                "cells": [
                    {
                        "prestation": prestation,
                        "price": tarifs.get((article.pk, prestation.pk)),
                        "has_price": (article.pk, prestation.pk) in tarifs,
                    }
                    for prestation in prestations
                ],
            }
        )
    return rows


def catalog_view(request):
    tab = request.GET.get("tab", "tarifs")
    if tab not in {"tarifs", "articles", "prestations", "couleurs", "remises"}:
        tab = "tarifs"
    prestations = list(Prestation.objects.all())
    context = {
        "tab": tab,
        "prestations": prestations,
        "prestation_form": PrestationForm(),
        "prestation_edit_form": PrestationEditForm(),
        "color_form": ColorForm(),
        "remise_form": RemiseForm(),
        "remise_edit_form": RemiseEditForm(),
        "article_count": Article.objects.count(),
        "prestation_count": len(prestations),
        "color_count": CouleurPersonnalisee.objects.count(),
        "remise_count": Remise.objects.count(),
    }
    if tab == "tarifs":
        context.update(
            {
                "articles": list(Article.objects.all()),
                "rows": _matrix_rows(prestations),
            }
        )
    elif tab == "articles":
        context["articles"] = list(Article.objects.prefetch_related("options", "tarifs"))
    elif tab == "prestations":
        context["prestations"] = prestations
        context["prestation_rows"] = prestations
    elif tab == "couleurs":
        context["colors"] = list(CouleurPersonnalisee.objects.all())
    else:
        context["remises"] = list(Remise.objects.all())
    return render(request, "catalog/index.html", context)


def catalog_price_cell(request):
    article = get_object_or_404(Article, pk=request.GET.get("article") or request.POST.get("article"))
    prestation = get_object_or_404(
        Prestation, pk=request.GET.get("prestation") or request.POST.get("prestation")
    )
    tarif = Tarif.objects.filter(article=article, prestation=prestation).first()
    if request.method == "POST":
        form = PriceCellForm(request.POST)
        if form.is_valid():
            price = form.cleaned_data["prix"]
            if price is None:
                if tarif:
                    tarif.delete()
                tariff = None
            else:
                tariff, _created = Tarif.objects.update_or_create(
                    article=article, prestation=prestation, defaults={"prix": price}
                )
            return render(
                request,
                "catalog/_price_cell.html",
                {
                    "article": article,
                    "prestation": prestation,
                    "price": tariff.prix if tariff else None,
                    "has_price": tariff is not None,
                },
            )
        return render(
            request,
            "catalog/_price_edit.html",
            {
                "article": article,
                "prestation": prestation,
                "price": tarif.prix if tarif else None,
                "has_price": tarif is not None,
                "form": form,
                "error": "Prix invalide.",
            },
        )

    if request.GET.get("edit") == "0":
        return render(
            request,
            "catalog/_price_cell.html",
            {
                "article": article,
                "prestation": prestation,
                "price": tarif.prix if tarif else None,
                "has_price": tarif is not None,
            },
        )
    form = PriceCellForm(initial={"prix": str(tarif.prix) if tarif else ""})
    return render(
        request,
        "catalog/_price_edit.html",
        {
            "article": article,
            "prestation": prestation,
            "price": tarif.prix if tarif else None,
            "has_price": tarif is not None,
            "form": form,
        },
    )


def _article_context(article=None, form=None, option_form=None, option_error=None, open_option_form=False):
    return {
        "article": article,
        "form": form or ArticleForm(article=article),
        "option_form": option_form or OptionForm(),
        "option_edit_form": OptionEditForm(),
        "option_error": option_error,
        "open_option_form": open_option_form,
    }


def _save_article_prices(article: Article, form: ArticleForm):
    for prestation in form.prestations:
        value = form.cleaned_data.get(f"prix_{prestation.pk}")
        if value is None:
            Tarif.objects.filter(article=article, prestation=prestation).delete()
        else:
            Tarif.objects.update_or_create(
                article=article, prestation=prestation, defaults={"prix": value}
            )


def article_create(request):
    if request.method == "POST":
        form = ArticleForm(request.POST, request.FILES)
        if Article.objects.filter(nom__iexact=form.data.get("nom", "").strip()).exists():
            form.add_error("nom", "Un article porte déjà ce nom.")
        if form.is_valid():
            image = ""
            if form.cleaned_data.get("photo"):
                image = save_uploaded_image(form.cleaned_data["photo"], "articles")
            article = Article.objects.create(
                nom=form.cleaned_data["nom"].strip(),
                description=(form.cleaned_data.get("description") or "").strip(),
                image=image,
            )
            _save_article_prices(article, form)
            messages.success(request, "Article créé. Vous pouvez ajouter ses options.")
            return redirect("article_edit", pk=article.pk)
        return render(
            request,
            "catalog/article_form.html",
            _article_context(form=form),
        )
    return render(
        request,
        "catalog/article_form.html",
        _article_context(),
    )


def article_edit(request, pk):
    article = get_object_or_404(Article.objects.prefetch_related("options", "tarifs"), pk=pk)
    action = request.POST.get("form_action", "save_article") if request.method == "POST" else ""

    if request.method == "POST" and action == "delete_option":
        option = get_object_or_404(ArticleOption, pk=request.POST.get("option_id"), article=article)
        option.delete()
        messages.success(request, "Option supprimée.")
        return redirect("article_edit", pk=article.pk)

    if request.method == "POST" and action == "add_option":
        option_form = OptionForm(request.POST, request.FILES)
        if option_form.is_valid():
            if ArticleOption.objects.filter(
                article=article, nom__iexact=option_form.cleaned_data["nom"].strip()
            ).exists():
                option_form.add_error("nom", "Cette option existe déjà pour cet article.")
            else:
                image = ""
                if option_form.cleaned_data.get("photo"):
                    image = save_uploaded_image(option_form.cleaned_data["photo"], "options")
                ArticleOption.objects.create(
                    article=article,
                    nom=option_form.cleaned_data["nom"].strip(),
                    description=(option_form.cleaned_data.get("description") or "").strip(),
                    image=image,
                )
                messages.success(request, "Option ajoutée.")
                return redirect("article_edit", pk=article.pk)
        return render(
            request,
            "catalog/article_form.html",
            _article_context(
                article=article,
                option_form=option_form,
                option_error="Vérifiez les informations de l'option.",
                open_option_form=True,
            ),
        )

    if request.method == "POST" and action == "edit_option":
        option = get_object_or_404(
            ArticleOption, pk=request.POST.get("option_id"), article=article
        )
        edit_form = OptionEditForm(request.POST, request.FILES)
        if edit_form.is_valid():
            nom = edit_form.cleaned_data["nom"].strip()
            if ArticleOption.objects.filter(
                article=article, nom__iexact=nom
            ).exclude(pk=option.pk).exists():
                messages.error(request, "Cette option existe déjà pour cet article.")
            else:
                option.nom = nom
                option.description = (
                    edit_form.cleaned_data.get("description") or ""
                ).strip()
                if edit_form.cleaned_data.get("photo"):
                    option.image = save_uploaded_image(
                        edit_form.cleaned_data["photo"], "options"
                    )
                elif edit_form.cleaned_data.get("remove_photo"):
                    option.image = ""
                option.save()
                messages.success(request, "Option mise à jour.")
            return redirect("article_edit", pk=article.pk)
        errors = edit_form.errors.get("nom") or edit_form.errors.get("photo")
        messages.error(
            request,
            f"Option invalide : {errors[0]}" if errors else "Option invalide.",
        )
        return redirect("article_edit", pk=article.pk)

    if request.method == "POST":
        form = ArticleForm(request.POST, request.FILES, article=article)
        nom = form.data.get("nom", "").strip()
        if Article.objects.filter(nom__iexact=nom).exclude(pk=article.pk).exists():
            form.add_error("nom", "Un article porte déjà ce nom.")
        if form.is_valid():
            article.nom = form.cleaned_data["nom"].strip()
            article.description = (form.cleaned_data.get("description") or "").strip()
            if form.cleaned_data.get("photo"):
                article.image = save_uploaded_image(form.cleaned_data["photo"], "articles")
            elif form.cleaned_data.get("remove_photo"):
                article.image = ""
            article.save()
            _save_article_prices(article, form)
            messages.success(request, "Article mis à jour.")
            return redirect("article_edit", pk=article.pk)
        return render(
            request,
            "catalog/article_form.html",
            _article_context(article=article, form=form),
        )

    return render(
        request,
        "catalog/article_form.html",
        _article_context(article=article),
    )


def article_delete(request, pk):
    if request.method != "POST":
        raise Http404
    article = get_object_or_404(Article, pk=pk)
    name = article.nom
    try:
        article.delete()
        messages.success(request, f"Article « {name} » supprimé.")
    except ProtectedError:
        messages.error(
            request,
            "Cet article est utilisé dans une commande et ne peut pas être supprimé.",
        )
    return redirect(f"{reverse('catalog')}?tab=articles")


def prestation_create(request):
    if request.method != "POST":
        raise Http404
    form = PrestationForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, "Prestation créée.")
    else:
        message = form.errors.get("nom")
        messages.error(
            request,
            f"Impossible de créer la prestation : {message[0]}" if message else "Prestation invalide.",
        )
    return redirect("/catalog/?tab=prestations")


def prestation_edit(request, pk):
    if request.method != "POST":
        raise Http404
    prestation = get_object_or_404(Prestation, pk=pk)
    form = PrestationEditForm(request.POST, instance=prestation)
    if form.is_valid():
        form.save()
        messages.success(request, "Prestation mise à jour.")
    else:
        errors = form.errors.get("nom")
        messages.error(
            request,
            f"Prestation invalide : {errors[0]}" if errors else "Prestation invalide.",
        )
    return redirect("/catalog/?tab=prestations")


def prestation_delete(request, pk):
    if request.method != "POST":
        raise Http404
    prestation = get_object_or_404(Prestation, pk=pk)
    name = prestation.nom
    try:
        prestation.delete()
        messages.success(request, f"Prestation « {name} » supprimée.")
    except ProtectedError:
        messages.error(
            request,
            "Cette prestation est utilisée dans une commande et ne peut pas être supprimée.",
        )
    return redirect("/catalog/?tab=prestations")


def color_create(request):
    if request.method != "POST":
        raise Http404
    form = ColorForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, "Couleur ajoutée.")
    else:
        errors = form.errors.get("nom") or form.errors.get("hex")
        messages.error(
            request,
            f"Couleur invalide : {errors[0]}" if errors else "Couleur invalide.",
        )
    return redirect("/catalog/?tab=couleurs")


def color_delete(request, pk):
    if request.method != "POST":
        raise Http404
    color = get_object_or_404(CouleurPersonnalisee, pk=pk)
    color.delete()
    messages.success(request, "Couleur supprimée.")
    return redirect("/catalog/?tab=couleurs")


def remise_create(request):
    if request.method != "POST":
        raise Http404
    form = RemiseForm(request.POST)
    if form.is_valid():
        form.save()
        messages.success(request, "Remise ajoutée.")
    else:
        errors = form.errors.get("nom") or form.errors.get("pourcentage")
        messages.error(
            request,
            f"Remise invalide : {errors[0]}" if errors else "Remise invalide.",
        )
    return redirect("/catalog/?tab=remises")


def remise_edit(request, pk):
    if request.method != "POST":
        raise Http404
    remise = get_object_or_404(Remise, pk=pk)
    form = RemiseEditForm(request.POST, instance=remise)
    if form.is_valid():
        form.save()
        messages.success(request, "Remise mise à jour.")
    else:
        errors = form.errors.get("nom") or form.errors.get("pourcentage")
        messages.error(
            request,
            f"Remise invalide : {errors[0]}" if errors else "Remise invalide.",
        )
    return redirect("/catalog/?tab=remises")


def remise_delete(request, pk):
    if request.method != "POST":
        raise Http404
    remise = get_object_or_404(Remise, pk=pk)
    name = remise.nom
    remise.delete()
    messages.success(request, f"Remise « {name} » supprimée.")
    return redirect("/catalog/?tab=remises")


def catalog_export_csv(request):
    prestations = list(Prestation.objects.all())
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    filename = f"tarifs-{timezone.localdate():%Y%m%d}.csv"
    response["Content-Disposition"] = f'attachment; filename="{escape_uri_path(filename)}"'
    response.write("\ufeff")
    writer = csv.writer(response, delimiter=";")
    writer.writerow(["Article", *[p.nom for p in prestations]])
    for row in _matrix_rows(prestations):
        writer.writerow(
            [
                row["article"].nom,
                *[
                    f"{cell['price']:.2f}".replace(".", ",") if cell["price"] is not None else ""
                    for cell in row["cells"]
                ],
            ]
        )
    return response


def catalog_print(request):
    prestations = list(Prestation.objects.all())
    return render(
        request,
        "catalog/print.html",
        {"prestations": prestations, "rows": _matrix_rows(prestations)},
    )
