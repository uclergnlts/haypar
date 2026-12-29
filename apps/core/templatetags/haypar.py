from django import template
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from apps.core.icons import ICONS
from apps.core.money import format_kurus

register = template.Library()
MONTHS = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


@register.filter
def tl(kurus):
    return format_kurus(kurus) if kurus is not None else "Belirtilmedi"


@register.filter
def day(value):
    """12 Aralık 2026 biçimi, İstanbul saatiyle."""
    if not value:
        return ""
    local = timezone.localtime(value)
    return f"{local.day} {MONTHS[local.month - 1]} {local.year}"


@register.filter
def daytime(value):
    if not value:
        return ""
    local = timezone.localtime(value)
    return f"{local.day} {MONTHS[local.month - 1]} {local.year} {local:%H:%M}"


@register.filter
def month(value):
    if not value:
        return ""
    local = timezone.localtime(value)
    return f"{MONTHS[local.month - 1]} {local.year}"


@register.filter
def get(mapping, key):
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def first_error(errors, key):
    value = (errors or {}).get(key)
    return value[0] if value else ""


@register.simple_tag
def icon(name, extra=""):
    """Süs ikonu. Ekran okuyucuya kapalıdır, anlamı yanındaki yazı ya da aria-label taşır."""
    return format_html('<svg class="i{}" viewBox="0 0 24 24" aria-hidden="true">{}</svg>', f" {extra}" if extra else "", mark_safe(ICONS[name]))  # noqa: S308 - sabit sözlük


@register.simple_tag
def field(bound, **attrs):
    """Etiket, alan, yardım metni ve hata iletisini birlikte basar."""
    widget_attrs = dict(attrs)
    described = []
    if bound.help_text:
        described.append(f"{bound.auto_id}-help")
    if bound.errors:
        described.append(f"{bound.auto_id}-error")
        widget_attrs["aria-invalid"] = "true"
    if described:
        widget_attrs["aria-describedby"] = " ".join(described)
    if bound.field.required:
        widget_attrs["required"] = True
    help_html = format_html('<p class="help" id="{}-help">{}</p>', bound.auto_id, bound.help_text) if bound.help_text else ""
    error_html = (
        format_html('<p class="field-error" id="{}-error"><span aria-hidden="true">! </span>{}</p>', bound.auto_id, bound.errors[0]) if bound.errors else ""
    )
    if bound.field.widget.input_type == "checkbox" if hasattr(bound.field.widget, "input_type") else False:
        return format_html(
            '<div class="field check{}"><label>{} <span>{}</span></label>{}{}</div>',
            " has-error" if bound.errors else "",
            bound.as_widget(attrs=widget_attrs),
            bound.label,
            help_html,
            error_html,
        )
    return format_html(
        '<div class="field{}"><label for="{}">{}{}</label>{}{}{}</div>',
        " has-error" if bound.errors else "",
        bound.id_for_label,
        bound.label,
        "" if bound.field.required else format_html(' <span class="optional">(isteğe bağlı)</span>'),
        bound.as_widget(attrs=widget_attrs),
        help_html,
        error_html,
    )


@register.filter
def age(min_days, max_days):
    from apps.listings.selectors import age_text

    return age_text(min_days, max_days)
