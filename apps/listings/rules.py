"""İlan kuralları: tamlık denetimi, fiyat uyarısı, mesafe ve eşleşme."""

import math
from fractions import Fraction

from django.utils import timezone

from apps.core.money import median
from apps.core.text import CONTACT_FLAGS, contact_flags

from .models import ACTIVE, SALE, WANT, Listing

STEP_OF_FIELD = {
    "species": 1, "breed": 1, "purpose": 1, "sex": 1, "qty": 1, "age_min": 1, "age_max": 1,
    "amount": 2, "district": 2, "province": 2, "sale_mode": 2, "price_mode": 2,
    "title": 3, "description": 3, "media": 3,
}  # fmt: skip
REJECT_FIELDS = [
    ("species", "Hayvan bilgileri"),
    ("amount", "Fiyat"),
    ("district", "Yer"),
    ("title", "Başlık"),
    ("description", "Açıklama"),
    ("media", "Fotoğraf veya video"),
]


def public_filter(now=None):
    """Herkese açık kayıt koşulu: aktif, süresi dolmamış, sahibi etkin, türü açık."""
    return {
        "status": ACTIVE,
        "expires_at__gt": now or timezone.now(),
        "owner__status": "active",
        "species__enabled": True,
    }


def media_errors(listing, media):
    if listing.kind == WANT:
        return {}
    images = [m for m in media if m.kind == "image"]
    if any(m.state == "failed" for m in media):
        return {"media": "İşlenemeyen dosyayı kaldır ya da yeniden yükle."}
    if any(m.state == "queued" for m in media):
        return {"media": "Dosyalar hâlâ işleniyor. Bittiğinde tekrar dene."}
    if not images:
        return {"media": "En az bir fotoğraf ekle."}
    if len(images) > 10:
        return {"media": "En çok 10 fotoğraf ekleyebilirsin."}
    if len(media) - len(images) > 1:
        return {"media": "En çok bir video ekleyebilirsin."}
    return {}


def full_errors(listing, media):
    """Yayına gönderilmeden önce tüm kaydı denetler. Alan adı -> ileti."""
    errors = {}
    if not listing.species.enabled:
        errors["species"] = "Bu tür şu anda ilana kapalı."
    if listing.kind == SALE and listing.breed_id is None:
        errors["breed"] = "Irk seç."
    if listing.breed_id and listing.breed.species_id != listing.species_id:
        errors["breed"] = "Bu ırk seçilen türe ait değil."
    if listing.qty < 1:
        errors["qty"] = "Adet en az 1 olmalı."
    if listing.age_min_days > listing.age_max_days:
        errors["age_max"] = "En büyük yaş, en küçük yaştan az olamaz."
    if not listing.amount_kurus or listing.amount_kurus <= 0:
        errors["amount"] = "Tutar yaz."
    if listing.district_id is None:
        errors["district"] = "İl ve ilçe seç."
    if len(listing.title) < 10:
        errors["title"] = "Başlık en az 10 karakter olmalı."
    if len(listing.description) < 30:
        errors["description"] = "Açıklama en az 30 karakter olmalı."
    errors.update(media_errors(listing, media))
    return errors


def text_flags(listing):
    return contact_flags(f"{listing.title}\n{listing.description}")


def has_contact_flags(listing):
    return any(flag in CONTACT_FLAGS for flag in text_flags(listing))


def price_flags(listing):
    """Pilot veri kalitesi eşikleri. Yalnız satılık ilanlarda uygulanır."""
    unit = listing.unit_fraction
    if listing.kind != SALE or unit is None:
        return []
    flags = set()
    if unit < 10 * 100 or (listing.species.slug == "cattle" and unit < 1000 * 100):
        flags.add("price_low")
    others = (
        Listing.objects.filter(kind=SALE, species_id=listing.species_id, **public_filter())
        .exclude(pk=listing.pk)
        .values_list("price_mode", "amount_kurus", "qty")
    )
    units = [Fraction(amount, qty) if mode == "total" else Fraction(amount) for mode, amount, qty in others]
    if len(units) >= 10:
        mid = median(units)
        if unit * 10 < mid:
            flags.add("price_low")
        if unit > mid * 10:
            flags.add("price_high")
    return sorted(flags)


def distance_km(a, b):
    """İlçe merkezleri arasında Haversine, R=6371 km. Koordinat yoksa None."""
    if a is None or b is None or not a.has_coords or not b.has_coords:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (a.lat, a.lon, b.lat, b.lon))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(min(1.0, math.sqrt(h)))


def is_match(want, sale):
    """Talep ile satılık ilan eşleşir mi? Görünürlük ve engel ayrıca denetlenir."""
    if want.kind != WANT or sale.kind != SALE or want.owner_id == sale.owner_id:
        return False
    if want.species_id != sale.species_id or want.purpose != sale.purpose:
        return False
    if want.breed_id and want.breed_id != sale.breed_id:
        return False
    if want.sex != "any" and want.sex != sale.sex:
        return False
    if sale.age_min_days < want.age_min_days or sale.age_max_days > want.age_max_days:
        return False
    if sale.unit_fraction is None or want.amount_kurus is None or sale.unit_fraction > want.amount_kurus:
        return False
    if sale.split:
        if sale.qty < want.qty:
            return False
    elif sale.qty != want.qty:
        return False
    if want.radius_km is None:
        return want.district_id is not None and want.district_id == sale.district_id
    if want.district_id == sale.district_id:
        return True
    distance = distance_km(want.district, sale.district)
    return distance is not None and distance <= want.radius_km
