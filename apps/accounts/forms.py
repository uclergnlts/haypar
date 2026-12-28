from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from apps.core.forms import BaseForm
from apps.core.text import clean_line, has_html

from .models import User

_PASSWORD_HELP = "En az 10 karakter. Yalnız rakamdan oluşmasın, kolay tahmin edilmesin."
_TR_PASSWORD = {
    "password_too_short": "Parola en az 10 karakter olmalı.",
    "password_too_common": "Bu parola çok yaygın. Başka bir parola seç.",
    "password_entirely_numeric": "Parola yalnız rakamlardan oluşamaz.",
    "password_too_similar": "Parola e-posta ya da adına çok benziyor.",
}


def check_password_rules(password, user=None):
    try:
        validate_password(password, user)
    except ValidationError as exc:
        raise ValidationError([_TR_PASSWORD.get(e.code, "Parola yeterince güçlü değil.") for e in exc.error_list]) from exc


def _plain(value, label):
    value = clean_line(value)
    if has_html(value):
        raise ValidationError(f"{label} içinde HTML kullanılamaz.")
    return value


class RegisterForm(BaseForm):
    display_name = forms.CharField(label="Görünen ad", min_length=2, max_length=50, widget=forms.TextInput(attrs={"autocomplete": "name"}))
    email = forms.EmailField(label="E-posta", max_length=254, widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    password = forms.CharField(label="Parola", help_text=_PASSWORD_HELP, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_display_name(self):
        return _plain(self.cleaned_data["display_name"], "Görünen ad")

    def clean_email(self):
        return User.objects.normalize(self.cleaned_data["email"])

    def clean(self):
        data = super().clean()
        if data.get("password"):
            probe = User(email=data.get("email", ""), display_name=data.get("display_name", ""))
            try:
                check_password_rules(data["password"], probe)
            except ValidationError as exc:
                self.add_error("password", exc)
        return data


class LoginForm(BaseForm):
    email = forms.EmailField(label="E-posta", widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    password = forms.CharField(label="Parola", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))


class ForgotForm(BaseForm):
    email = forms.EmailField(label="E-posta", widget=forms.EmailInput(attrs={"autocomplete": "email"}))


class ResetForm(BaseForm):
    password = forms.CharField(label="Yeni parola", help_text=_PASSWORD_HELP, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_password(self):
        check_password_rules(self.cleaned_data["password"])
        return self.cleaned_data["password"]


class ProfileForm(BaseForm):
    display_name = forms.CharField(label="Görünen ad", min_length=2, max_length=50)
    farm_name = forms.CharField(label="Çiftlik adı", max_length=80, required=False, help_text="İsteğe bağlı. Kendi beyanındır, doğrulanmaz.")
    bio = forms.CharField(label="Tanıtım", max_length=300, required=False, widget=forms.Textarea(attrs={"rows": 3}))
    match_opt_in = forms.BooleanField(label="Alım talebime uyan ilan çıkınca bildirim gönder", required=False)
    notify_email = forms.BooleanField(label="Okunmamış bildirimleri e-postayla da hatırlat", required=False)

    def clean_display_name(self):
        return _plain(self.cleaned_data["display_name"], "Görünen ad")

    def clean_farm_name(self):
        return _plain(self.cleaned_data["farm_name"], "Çiftlik adı")

    def clean_bio(self):
        return _plain(self.cleaned_data["bio"], "Tanıtım")


class PasswordConfirmForm(BaseForm):
    password = forms.CharField(label="Parolan", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))
