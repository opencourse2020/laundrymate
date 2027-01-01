from __future__ import annotations

from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.core.exceptions import ValidationError
from django.core.files.storage import default_storage
from django.utils.text import slugify

from .models import (
    Article,
    Client,
    CouleurPersonnalisee,
    Paiement,
    Prestation,
    Remise,
)


class StyledFormMixin:
    def style_fields(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.HiddenInput):
                continue
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", "form-check-input")
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                widget.attrs.setdefault("class", "form-select")
            elif isinstance(widget, forms.FileInput):
                widget.attrs.setdefault("class", "form-control")
            else:
                widget.attrs.setdefault("class", "form-control")


class AppLoginForm(AuthenticationForm):
    username = forms.CharField(
        label="Identifiant",
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username"}),
    )
    password = forms.CharField(
        label="Mot de passe",
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_staff:
            raise ValidationError(
                "Ce compte n'a pas accès à l'application. Utilisez un compte propriétaire.",
                code="inactive",
            )


class StyledPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")


class ClientForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Client
        fields = ["nom", "telephone", "email", "adresse", "type", "notes"]
        labels = {
            "nom": "Nom",
            "telephone": "Téléphone",
            "email": "E-mail",
            "adresse": "Adresse",
            "type": "Type de client",
            "notes": "Notes",
        }
        widgets = {
            "nom": forms.TextInput(attrs={"placeholder": "Ex : Dupont Jean"}),
            "telephone": forms.TextInput(attrs={"placeholder": "+212 6 00 00 00 00"}),
            "email": forms.EmailInput(attrs={"placeholder": "client@email.com"}),
            "adresse": forms.TextInput(attrs={"placeholder": "Rue, ville..."}),
            "notes": forms.Textarea(attrs={"rows": 2, "placeholder": "Informations complémentaires..."}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["nom"].required = False
        self.style_fields()

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("nom") and cleaned.get("type") != Client.Type.PASSAGE:
            self.add_error("nom", "Le nom est obligatoire pour ce type de client.")
        return cleaned


class QuickClientForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Client
        fields = ["nom", "telephone", "type"]
        labels = {"nom": "Nom", "telephone": "Téléphone", "type": "Type"}
        widgets = {
            "nom": forms.TextInput(attrs={"placeholder": "Ex : Dupont Jean"}),
            "telephone": forms.TextInput(attrs={"placeholder": "+212 6 00 00 00 00"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["type"].choices = [
            (Client.Type.PARTICULIER, "Particulier"),
            (Client.Type.PROFESSIONNEL, "Professionnel"),
        ]
        self.fields["nom"].required = True
        self.style_fields()


class CheckoutForm(StyledFormMixin, forms.Form):
    retrait_date = forms.DateField(
        label="Date de retrait",
        widget=forms.DateInput(
            attrs={
                "type": "date",
                "id": "pos-retrait-date",
                "form": "pos-checkout-form",
            },
            format="%Y-%m-%d",
        ),
        input_formats=["%Y-%m-%d"],
    )
    retrait_heure = forms.TimeField(
        label="Heure de retrait",
        widget=forms.TimeInput(
            attrs={
                "type": "time",
                "id": "pos-retrait-heure",
                "form": "pos-checkout-form",
            },
            format="%H:%M",
        ),
        input_formats=["%H:%M", "%H:%M:%S"],
    )
    urgence = forms.BooleanField(
        label="Commande urgente",
        required=False,
        widget=forms.CheckboxInput(
            attrs={"form": "pos-checkout-form", "id": "pos-urgence"}
        ),
    )
    notes = forms.CharField(
        label="Notes",
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 2,
                "placeholder": "Instructions particulières...",
                "form": "pos-checkout-form",
                "id": "pos-notes",
            }
        ),
    )
    extra_remise = forms.DecimalField(
        label="Extra-Remise",
        required=False,
        min_value=0,
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={
                "step": "0.01",
                "min": "0",
                "placeholder": "0,00",
                "form": "pos-checkout-form",
                "id": "pos-extra-remise",
            }
        ),
    )
    payment_amount = forms.DecimalField(
        label="Montant à encaisser maintenant",
        required=False,
        min_value=0,
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(
            attrs={"step": "0.01", "min": "0", "id": "pos-payment-amount"}
        ),
    )
    payment_mode = forms.ChoiceField(
        label="Mode de paiement",
        required=False,
        choices=Paiement.Mode.choices,
        initial=Paiement.Mode.ESPECES,
        widget=forms.Select(attrs={"id": "pos-payment-mode"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
        for name in ["retrait_date", "retrait_heure", "urgence", "notes", "extra_remise"]:
            self.fields[name].widget.attrs["form"] = "pos-checkout-form"

    def clean_payment_amount(self):
        return self.cleaned_data.get("payment_amount") or 0


class PaymentForm(StyledFormMixin, forms.Form):
    amount = forms.DecimalField(
        label="Montant (DH)",
        min_value=0.01,
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
    )
    mode = forms.ChoiceField(label="Mode", choices=Paiement.Mode.choices)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class AdjustmentForm(StyledFormMixin, forms.Form):
    montant = forms.DecimalField(
        label="Remise à appliquer (DH)",
        min_value=0.01,
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class PickupPaymentForm(StyledFormMixin, forms.Form):
    payment_amount = forms.DecimalField(
        label="Montant encaissé maintenant",
        min_value=0,
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
    )
    mode = forms.ChoiceField(
        label="Mode de paiement", choices=Paiement.Mode.choices, required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class ArticleForm(StyledFormMixin, forms.Form):
    nom = forms.CharField(
        label="Nom de l'article",
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "Ex : Chemise"}),
    )
    description = forms.CharField(
        label="Description",
        required=False,
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "Optionnel"}),
    )
    photo = forms.ImageField(
        label="Photo",
        required=False,
        widget=forms.ClearableFileInput(
            attrs={"accept": "image/jpeg,image/png,image/webp"}
        ),
    )
    remove_photo = forms.BooleanField(label="Retirer la photo actuelle", required=False)

    def __init__(self, *args, article: Article | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.article = article
        self.prestations = list(Prestation.objects.all())
        existing = {}
        if article:
            existing = {t.prestation_id: t.prix for t in article.tarifs.all()}
            self.fields["nom"].initial = article.nom
            self.fields["description"].initial = article.description
        for prestation in self.prestations:
            field_name = f"prix_{prestation.pk}"
            self.fields[field_name] = forms.DecimalField(
                label=prestation.nom,
                required=False,
                min_value=0,
                max_digits=10,
                decimal_places=2,
                initial=existing.get(prestation.pk),
                widget=forms.NumberInput(
                    attrs={
                        "step": "0.01",
                        "min": "0",
                        "placeholder": "—",
                        "class": "form-control form-control-sm text-end price-input",
                    }
                ),
            )
        self.price_fields = [
            (prestation, self[f"prix_{prestation.pk}"]) for prestation in self.prestations
        ]
        self.style_fields()
        for field_name in [f"prix_{p.pk}" for p in self.prestations]:
            self.fields[field_name].widget.attrs["class"] = "form-control form-control-sm text-end price-input"

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if not photo:
            return photo
        if photo.size > 5 * 1024 * 1024:
            raise ValidationError("La photo dépasse 5 Mo.")
        if photo.content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValidationError("Format non accepté : utilisez JPEG, PNG ou WebP.")
        return photo

    def price_values(self) -> dict:
        return {
            prestation.pk: self.cleaned_data.get(f"prix_{prestation.pk}")
            for prestation in self.prestations
            if self.cleaned_data.get(f"prix_{prestation.pk}") is not None
        }


class OptionForm(StyledFormMixin, forms.Form):
    nom = forms.CharField(
        label="Nom de l'option",
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "Ex : Manches longues"}),
    )
    description = forms.CharField(
        label="Description",
        required=False,
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "Optionnel"}),
    )
    photo = forms.ImageField(
        label="Photo",
        required=False,
        widget=forms.ClearableFileInput(
            attrs={"accept": "image/jpeg,image/png,image/webp"}
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
        for field_name, widget_id in {
            "nom": "option-nom",
            "description": "option-description",
            "photo": "option-photo",
        }.items():
            self.fields[field_name].widget.attrs["id"] = widget_id

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo:
            if photo.size > 5 * 1024 * 1024:
                raise ValidationError("La photo dépasse 5 Mo.")
            if photo.content_type not in {"image/jpeg", "image/png", "image/webp"}:
                raise ValidationError("Format non accepté : utilisez JPEG, PNG ou WebP.")
        return photo


class OptionEditForm(OptionForm):
    remove_photo = forms.BooleanField(
        label="Retirer la photo actuelle", required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, widget_id in {
            "nom": "option-edit-nom",
            "description": "option-edit-description",
            "photo": "option-edit-photo",
            "remove_photo": "option-edit-remove-photo",
        }.items():
            self.fields[field_name].widget.attrs["id"] = widget_id
        for field_name, edit_field in {
            "nom": "name",
            "description": "description",
            "remove_photo": "removePhoto",
        }.items():
            self.fields[field_name].widget.attrs["data-edit-field"] = edit_field


class PrestationForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Prestation
        fields = ["nom", "description"]
        labels = {"nom": "Nom", "description": "Description"}
        widgets = {
            "nom": forms.TextInput(attrs={"placeholder": "Ex : Nettoyage à sec"}),
            "description": forms.TextInput(attrs={"placeholder": "Optionnel"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
        for field_name, widget_id in {
            "nom": "prestation-nom",
            "description": "prestation-description",
        }.items():
            self.fields[field_name].widget.attrs["id"] = widget_id


class PrestationEditForm(PrestationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, widget_id in {
            "nom": "prestation-edit-nom",
            "description": "prestation-edit-description",
        }.items():
            self.fields[field_name].widget.attrs["id"] = widget_id
        for field_name, edit_field in {
            "nom": "name",
            "description": "description",
        }.items():
            self.fields[field_name].widget.attrs["data-edit-field"] = edit_field


class ColorForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = CouleurPersonnalisee
        fields = ["nom", "hex"]
        labels = {"nom": "Nom", "hex": "Teinte"}
        widgets = {
            "nom": forms.TextInput(attrs={"placeholder": "Ex : Turquoise"}),
            "hex": forms.TextInput(attrs={"type": "color"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
        for field_name, widget_id in {
            "nom": "color-nom",
            "hex": "color-hex",
        }.items():
            self.fields[field_name].widget.attrs["id"] = widget_id


class RemiseForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Remise
        fields = ["nom", "description", "pourcentage"]
        labels = {
            "nom": "Nom",
            "description": "Description",
            "pourcentage": "Pourcentage (%)",
        }
        widgets = {
            "nom": forms.TextInput(attrs={"placeholder": "Ex : Fidélité"}),
            "description": forms.TextInput(attrs={"placeholder": "Optionnel"}),
            "pourcentage": forms.NumberInput(
                attrs={"step": "0.01", "min": "0.01", "max": "100"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()
        for field_name, widget_id in {
            "nom": "remise-nom",
            "description": "remise-description",
            "pourcentage": "remise-pourcentage",
        }.items():
            self.fields[field_name].widget.attrs["id"] = widget_id


class RemiseEditForm(RemiseForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, widget_id in {
            "nom": "remise-edit-nom",
            "description": "remise-edit-description",
            "pourcentage": "remise-edit-pourcentage",
        }.items():
            self.fields[field_name].widget.attrs["id"] = widget_id
        for field_name, edit_field in {
            "nom": "name",
            "description": "description",
            "pourcentage": "pourcentage",
        }.items():
            self.fields[field_name].widget.attrs["data-edit-field"] = edit_field


class ReceiptBookForm(StyledFormMixin, forms.Form):
    debut = forms.IntegerField(
        label="Numéro de début",
        min_value=0,
        max_value=9900,
        widget=forms.NumberInput(attrs={"placeholder": "1"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class OpenCashForm(StyledFormMixin, forms.Form):
    fond_caisse = forms.DecimalField(
        label="Fond de caisse initial (DH)",
        min_value=0,
        max_digits=10,
        decimal_places=2,
        initial=0,
        widget=forms.NumberInput(attrs={"step": "0.01"}),
    )
    operateur = forms.CharField(
        label="Opérateur",
        max_length=120,
        initial="Caissier",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class ExpenseForm(StyledFormMixin, forms.Form):
    montant = forms.DecimalField(
        label="Montant (DH)",
        min_value=0.01,
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "0.01"}),
    )
    motif = forms.CharField(
        label="Motif",
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "Ex : Achat de solvant"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


class CloseCashForm(StyledFormMixin, forms.Form):
    total_reel = forms.DecimalField(
        label="Total réel en caisse (DH)",
        min_value=0,
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"step": "0.01"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.style_fields()


def save_uploaded_image(uploaded_file, folder: str) -> str:
    """Store an uploaded image under media/ and return its public URL."""
    if not uploaded_file:
        return ""
    extension = {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
    }.get(getattr(uploaded_file, "content_type", ""), ".jpg")
    base_name = slugify(uploaded_file.name.rsplit(".", 1)[0])[:40] or "photo"
    stored_path = default_storage.save(f"{folder}/{base_name}{extension}", uploaded_file)
    return f"{settings.MEDIA_URL}{stored_path}"


class PriceCellForm(forms.Form):
    prix = forms.CharField(required=False)

    def clean_prix(self):
        raw = (self.cleaned_data.get("prix") or "").strip().replace(",", ".")
        if raw == "":
            return None
        try:
            value = forms.DecimalField(
                min_value=0, max_digits=10, decimal_places=2
            ).clean(raw)
        except ValidationError as exc:
            raise ValidationError("Prix invalide.") from exc
        return value
