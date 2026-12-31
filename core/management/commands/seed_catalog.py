from __future__ import annotations

from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import Article, Prestation, RecuCarnet, Tarif
from core.services import create_receipt_book

PRESTATIONS = [
    ("Nettoyage à sec", "Nettoyage à sec solvant"),
    ("Lavage", "Lavage en machine"),
    ("Repassage", "Repassage seul"),
    ("Détachage", "Détachage ciblé"),
    ("Blanchiment", "Blanchiment blanc éclatant"),
    ("Pliage & emballage", "Pliage et emballage final"),
]

ARTICLES = [
    ("Chemise", "Chemise homme ou femme", "chemise.jpg"),
    ("Pantalon", "Pantalon classique ou jean", "pantalon.jpg"),
    ("Veste", "Veste ou blazer", "veste.jpg"),
    ("Robe", "Robe légère ou habillée", "robe.jpg"),
    ("Manteau", "Manteau ou caban", "manteau.jpg"),
    ("Costume 2 pièces", "Veste et pantalon", "costume-2-pieces.jpg"),
    ("Drap", "Drap de lit simple", "drap.jpg"),
    ("Couverture", "Couverture ou plaid", "couverture.jpg"),
    ("T-shirt", "T-shirt ou polo", "t-shirt.jpg"),
    ("Jupe", "Jupe courte ou longue", "jupe.jpg"),
    ("Nappe", "Nappe de table", "nappe.jpg"),
    ("Rideau", "Rideau ou voilage", "rideau.jpg"),
    ("Jalaba femme", "Jalaba traditionnelle femme", "jalaba-femme.jpg"),
    ("Jalaba homme", "Jalaba traditionnelle homme", "jalaba-homme.jpg"),
    ("Kaftan", "Kaftan traditionnel brodé", "kaftan.jpg"),
    ("Jabadore", "Jabadore traditionnel", "jabadore.jpg"),
    ("Jacket doudoune", "Doudoune ou jacket matelassé", "jacket-doudoune.jpg"),
    ("Foulard", "Foulard ou voile", "foulard.jpg"),
    ("Labssa 2 pièces", "Labssa en deux pièces", "labssa-2-pieces.jpg"),
    ("Dara3iya homme", "Dara3iya traditionnelle homme", "dara3iya-homme.jpg"),
]

TARIFS = {
    "Chemise": {"Nettoyage à sec": "15", "Repassage": "8"},
    "Pantalon": {"Nettoyage à sec": "20", "Repassage": "10"},
    "Veste": {"Nettoyage à sec": "35"},
    "Robe": {"Nettoyage à sec": "30"},
    "Manteau": {"Nettoyage à sec": "50"},
    "Costume 2 pièces": {"Nettoyage à sec": "60"},
    "Drap": {"Lavage": "25", "Repassage": "15"},
    "Couverture": {"Lavage": "40"},
    "T-shirt": {"Lavage": "10", "Repassage": "5"},
    "Jupe": {"Nettoyage à sec": "25"},
    "Nappe": {"Lavage": "30"},
    "Rideau": {"Lavage": "35"},
    "Jalaba femme": {
        "Lavage": "15",
        "Repassage": "8",
        "Nettoyage à sec": "30",
    },
    "Jalaba homme": {
        "Lavage": "15",
        "Repassage": "8",
        "Nettoyage à sec": "30",
    },
    "Kaftan": {"Nettoyage à sec": "60", "Repassage": "15"},
    "Jabadore": {"Nettoyage à sec": "50", "Lavage": "20"},
    "Jacket doudoune": {"Lavage": "25", "Nettoyage à sec": "40"},
    "Foulard": {"Lavage": "5", "Repassage": "3"},
    "Labssa 2 pièces": {
        "Lavage": "20",
        "Repassage": "10",
        "Nettoyage à sec": "40",
    },
    "Dara3iya homme": {
        "Lavage": "15",
        "Repassage": "8",
        "Nettoyage à sec": "30",
    },
}


class Command(BaseCommand):
    help = "Create the default catalogue, prices and an initial receipt book."

    @transaction.atomic
    def handle(self, *args, **options):
        prestation_objects = {}
        for name, description in PRESTATIONS:
            prestation, created = Prestation.objects.get_or_create(
                nom=name, defaults={"description": description}
            )
            prestation_objects[name] = prestation
            if created:
                self.stdout.write(f"  + prestation {name}")

        articles_created = 0
        for name, description, filename in ARTICLES:
            image = f"/static/img/articles/{filename}"
            article, created = Article.objects.get_or_create(
                nom=name, defaults={"description": description, "image": image}
            )
            if not article.image:
                article.image = image
                article.save(update_fields=["image"])
            if not article.description:
                article.description = description
                article.save(update_fields=["description"])
            if created:
                articles_created += 1
                self.stdout.write(f"  + article {name}")

        tariffs_created = 0
        for article_name, prices in TARIFS.items():
            article = Article.objects.get(nom=article_name)
            for prestation_name, price in prices.items():
                prestation = prestation_objects[prestation_name]
                _tarif, created = Tarif.objects.get_or_create(
                    article=article,
                    prestation=prestation,
                    defaults={"prix": Decimal(price)},
                )
                tariffs_created += int(created)

        if not RecuCarnet.objects.exists():
            create_receipt_book(1)
            self.stdout.write("  + carnet de reçus 0001 -> 0100")

        self.stdout.write(
            self.style.SUCCESS(
                f"Catalogue prêt : {Article.objects.count()} articles, "
                f"{Prestation.objects.count()} prestations, "
                f"{Tarif.objects.count()} tarifs "
                f"({articles_created} articles et {tariffs_created} tarifs ajoutés)."
            )
        )
