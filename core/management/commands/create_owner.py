from __future__ import annotations

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils.crypto import get_random_string


class Command(BaseCommand):
    help = "Create or update the single owner account used to sign in."

    def add_arguments(self, parser):
        parser.add_argument("--username", default=os.getenv("OWNER_USERNAME", "admin"))
        parser.add_argument("--password", default=os.getenv("OWNER_PASSWORD", ""))
        parser.add_argument("--email", default=os.getenv("OWNER_EMAIL", ""))
        parser.add_argument("--first-name", default=os.getenv("OWNER_FIRST_NAME", ""))
        parser.add_argument("--last-name", default=os.getenv("OWNER_LAST_NAME", ""))

    def handle(self, *args, **options):
        User = get_user_model()
        username = options["username"].strip()
        if not username:
            self.stderr.write(self.style.ERROR("Un identifiant est obligatoire."))
            return
        user = User.objects.filter(username__iexact=username).first()
        password = options["password"]
        generated = False
        if user is None:
            if not password:
                password = get_random_string(16)
                generated = True
            user = User.objects.create_superuser(
                username=username,
                email=options["email"],
                password=password,
                first_name=options["first_name"],
                last_name=options["last_name"],
            )
            self.stdout.write(self.style.SUCCESS(f"Compte propriétaire créé : {username}"))
        else:
            changed = []
            if not user.is_staff:
                user.is_staff = True
                changed.append("is_staff")
            if not user.is_superuser:
                user.is_superuser = True
                changed.append("is_superuser")
            if options["email"] and user.email != options["email"]:
                user.email = options["email"]
                changed.append("email")
            if options["first_name"]:
                user.first_name = options["first_name"]
                changed.append("first_name")
            if options["last_name"]:
                user.last_name = options["last_name"]
                changed.append("last_name")
            if password:
                user.set_password(password)
                changed.append("password")
            user.save()
            self.stdout.write(
                self.style.SUCCESS(f"Compte propriétaire mis à jour : {username}")
            )
        if generated:
            self.stdout.write("")
            self.stdout.write(self.style.WARNING("Identifiants de connexion :"))
            self.stdout.write(f"  Identifiant : {username}")
            self.stdout.write(f"  Mot de passe : {password}")
            self.stdout.write("Conservez ce mot de passe et changez-le après la première connexion.")
