from django import forms
from django.shortcuts import render

from .errors import FieldErrors
from .http import wants_json


class BaseForm(forms.Form):
    """Türkçe hata iletileri ve ortak görünüm."""

    error_css_class = "has-error"
    required_css_class = "is-required"

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.error_messages.setdefault("required", "Bu alan gerekli.")
            field.error_messages["required"] = "Bu alan gerekli."
            field.error_messages["invalid"] = field.error_messages.get("invalid_tr", "Geçerli bir değer yaz.")
            if "invalid_choice" in field.error_messages:
                field.error_messages["invalid_choice"] = "Listeden bir seçenek seç."
            if "max_length" in field.error_messages:
                field.error_messages["max_length"] = "En çok %(limit_value)d karakter yazabilirsin."
            if "min_length" in field.error_messages:
                field.error_messages["min_length"] = "En az %(limit_value)d karakter yazmalısın."
            if "min_value" in field.error_messages:
                field.error_messages["min_value"] = "En az %(limit_value)s olmalı."
            if "max_value" in field.error_messages:
                field.error_messages["max_value"] = "En çok %(limit_value)s olabilir."

    def error_dict(self):
        return {name: [str(e) for e in errors] for name, errors in self.errors.items()}


def apply_errors(form, exc):
    """Servisten gelen alan hatalarını forma işler."""
    for name, messages in exc.fields.items():
        for message in messages:
            form.add_error(name if name in form.fields else None, message)


def invalid(request, form, template, context=None, status=422):
    if wants_json(request):
        raise FieldErrors(form.error_dict())
    return render(request, template, {**(context or {}), "form": form}, status=status)
