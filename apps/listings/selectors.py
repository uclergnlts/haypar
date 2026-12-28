"""İlan okuma ve görünürlük kuralları."""

import math
import uuid
from datetime import timedelta
from fractions import Fraction
from urllib.parse import urlencode

from django.conf import settings
from django.db.models import Case, DecimalField, Exists, F, FloatField, OuterRef, Prefetch, Q, Value, When
from django.db.models.functions import ASin, Cast, Cos, Least, Power, Radians, Sin, Sqrt
from django.utils import timezone

from apps.catalog import selectors as catalog
from apps.core.errors import NotFound
from apps.core.money import format_fraction, format_kurus, median
from apps.core.text import normalize_tr

from . import rules
from .models import (
    ACTIVE,
    DELETED,
    DRAFT,
    EXPIRED,
    FULFILLED,
    HIDDEN,
    PENDING,
    PURPOSES,
    RADII,
    REJECTED,
    SALE,
    SEXES,
    SOLD,
    WANT,
    WITHDRAWN,
    Favorite,
    Listing,
    Match,
    Media,
)  # fmt: skip

SORTS = [("newest", "En yeni"), ("price_asc", "Fiyat artan"), ("price_desc", "Fiyat azalan"), ("distance", "En yakın")]
READY_MEDIA = Prefetch("media", queryset=Media.objects.filter(state="ready").order_by("position"), to_attr="ready_media")
RELATED = ("owner", "species", "breed", "district__province")
UNIT_PRICE = Case(
    When(price_mode="total", then=Cast(F("amount_kurus"), DecimalField(max_digits=30, decimal_places=10)) / F("qty")),
    default=Cast(F("amount_kurus"), DecimalField(max_digits=30, decimal_places=10)),
)


def public(kind=None, now=None):
    qs = Listing.objects.filter(**rules.public_filter(now))
    return qs.filter(kind=kind) if kind else qs


def distance_expr(origin):
    lat, lon = Value(origin.lat, output_field=FloatField()), Value(origin.lon, output_field=FloatField())
    half = Power(Sin(Radians(F("district__lat") - lat) / 2), 2) + Cos(Radians(lat)) * Cos(Radians(F("district__lat"))) * Power(
        Sin(Radians(F("district__lon") - lon) / 2), 2
    )
    return 6371 * 2 * ASin(Sqrt(Least(Value(1.0), half)))


def decorate(listings, user=None):
    """Kart için kapak, video işareti, favori ve fiyat kıyasını ekler."""
    listings = list(listings)
    favorites = set()
    if user is not None and user.is_authenticated and listings:
        favorites = set(Favorite.objects.filter(user=user, listing__in=listings).values_list("listing_id", flat=True))
    medians = medians_for(listings)
    for item in listings:
        ready = getattr(item, "ready_media", None)
        if ready is None:
            ready = [m for m in item.media.all() if m.state == "ready"]
        item.cover = next((m for m in ready if m.kind == "image"), None)
        item.has_video = any(m.kind == "video" for m in ready)
        item.is_favorite = item.pk in favorites
        item.price = price_view(item)
        item.compare = medians.get(item.pk)
    return listings


def price_view(listing):
    """Gösterim için fiyat metinleri. Yuvarlama yalnız burada yapılır."""
    unit = listing.unit_fraction
    if unit is None:
        return None
    label = listing.unit_label
    view = {"unit": f"{format_fraction(unit)}/{label}", "total": None, "summary": ""}
    if listing.kind == WANT:
        view["unit"] = f"En çok {format_fraction(unit)}/{label}"
        view["summary"] = view["unit"]
        return view
    if listing.qty > 1:
        view["total"] = f"{format_kurus(listing.total_kurus)} toplam"
        view["summary"] = f"{view['total']} · {view['unit']}"
    else:
        view["summary"] = view["unit"]
    return view


def age_text(min_days, max_days):
    def one(days):
        if days and days % 365 == 0:
            return f"{days // 365} yıl"
        if days and days % 30 == 0:
            return f"{days // 30} ay"
        return f"{days} gün"

    return one(min_days) if min_days == max_days else f"{one(min_days)} – {one(max_days)}"


def medians_for(listings):
    """“Benzer ilanlarda ortanca”: aynı il, tür, amaç, ırk ve satış biçimi, son 30 gün, kendisi hariç."""
    sales = [l for l in listings if l.kind == SALE and l.district_id and l.amount_kurus]
    if not sales:
        return {}
    now = timezone.now()

    def key_of(province, species, purpose, breed, split):
        return (province, species, purpose, breed, split)

    groups = {key_of(l.district.province_id, l.species_id, l.purpose, l.breed_id, l.split) for l in sales}
    condition = Q()
    for province, species, purpose, breed, split in groups:
        condition |= Q(district__province_id=province, species_id=species, purpose=purpose, breed_id=breed, split=split)
    rows = (
        public(SALE, now)
        .filter(condition, published_at__gte=now - timedelta(days=30))
        .values_list("pk", "district__province_id", "species_id", "purpose", "breed_id", "split", "price_mode", "amount_kurus", "qty")
    )
    samples = {}
    for pk, province, species, purpose, breed, split, mode, amount, qty in rows:
        unit = Fraction(amount, qty) if mode == "total" else Fraction(amount)
        samples.setdefault(key_of(province, species, purpose, breed, split), []).append((pk, unit))
    out = {}
    for item in sales:
        key = key_of(item.district.province_id, item.species_id, item.purpose, item.breed_id, item.split)
        units = [unit for pk, unit in samples.get(key, []) if pk != item.pk]
        result = {"n": len(units), "enough": len(units) >= 5, "median": None, "text": "", "position": "", "date": now}
        if result["enough"]:
            mid = median(units)
            own = item.unit_fraction
            result["median"] = mid
            result["text"] = f"{format_fraction(mid)}/{item.unit_label}"
            if own * 10 < mid * 9:
                result["position"] = "Ortancanın altında"
            elif own * 10 > mid * 11:
                result["position"] = "Ortancanın üstünde"
            else:
                result["position"] = "Ortancaya yakın"
        out[item.pk] = result
    return out


# --- arama ---------------------------------------------------------------

INT_PARAMS = ("min_price", "max_price", "min_qty", "max_qty", "min_days", "max_days")


class SearchQuery:
    """GET parametrelerini doğrular. Geçersiz değerler `errors` içinde toplanır."""

    def __init__(self, params, kind):
        self.kind = kind
        self.errors = {}
        self.values = {}
        self.order = []
        get = lambda key: (params.get(key) or "").strip()  # noqa: E731
        for key in params:
            if key not in self.order:
                self.order.append(key)
        self.q = get("q")[:80]
        self.species = self._choice(get("species"), {s.slug: s for s in catalog.species_list()}, "species")
        breeds = {b.slug: b for b in catalog.breeds_of(self.species)} if self.species else {}
        self.breed = self._choice(get("breed"), breeds, "breed")
        self.purpose = self._choice(get("purpose"), dict(PURPOSES), "purpose", raw=True)
        self.sex = self._choice(get("sex"), dict(SEXES), "sex", raw=True)
        self.province = self._choice(get("province"), {p.code: p for p in catalog.provinces()}, "province")
        self.district = None
        if get("district") and self.province:
            try:
                wanted = uuid.UUID(get("district"))
                self.district = next((d for d in catalog.districts_of(self.province) if d.pk == wanted), None)
            except ValueError:
                pass
            if self.district is None:
                self.errors["district"] = "İlçe bulunamadı."
        self.radius_km = None
        if get("radius_km"):
            if get("radius_km") in {str(r) for r in RADII} and self.district is not None and self.district.has_coords:
                self.radius_km = int(get("radius_km"))
            elif get("radius_km") not in {str(r) for r in RADII}:
                self.errors["radius_km"] = "Yarıçap 25, 50, 100 ya da 250 km olabilir."
        for key in INT_PARAMS:
            raw = get(key)
            setattr(self, key, None)
            if raw:
                if raw.isdigit() and len(raw) <= 15:
                    setattr(self, key, int(raw))
                else:
                    self.errors[key] = "Tam sayı olmalı."
        self.video = get("video") in ("1", "true", "on")
        self.split = get("split") in ("1", "true", "on")
        sort = get("sort") or "newest"
        if sort not in dict(SORTS):
            self.errors["sort"] = "Geçersiz sıralama."
            sort = "newest"
        if sort == "distance" and (self.district is None or not self.district.has_coords):
            sort = "newest"
        self.sort = sort
        page = get("page") or "1"
        self.page = int(page) if page.isdigit() and 0 < int(page) < 100000 else 1

    def _choice(self, value, options, name, raw=False):
        if not value:
            return None
        if value not in options:
            self.errors[name] = "Geçersiz seçenek."
            return None
        return value if raw else options[value]

    def origin(self):
        return self.district if self.district is not None and self.district.has_coords else None

    def active(self):
        """Etkin filtreler: (parametre, etiket). Adres çubuğundaki sırayla döner."""
        unit = "baş/adet"
        labels = {}
        if self.q:
            labels["q"] = f"“{self.q}”"
        if self.species:
            labels["species"] = self.species.title
        if self.breed:
            labels["breed"] = self.breed.title
        if self.purpose:
            labels["purpose"] = dict(PURPOSES)[self.purpose]
        if self.sex:
            labels["sex"] = dict(SEXES)[self.sex]
        if self.province:
            labels["province"] = self.province.name
        if self.district:
            labels["district"] = self.district.name
        if self.radius_km:
            labels["radius_km"] = f"{self.radius_km} km çevresi"
        if self.min_price is not None:
            labels["min_price"] = f"En az {format_kurus(self.min_price)}"
        if self.max_price is not None:
            labels["max_price"] = f"En çok {format_kurus(self.max_price)}"
        if self.min_qty is not None:
            labels["min_qty"] = f"En az {self.min_qty} {unit}"
        if self.max_qty is not None:
            labels["max_qty"] = f"En çok {self.max_qty} {unit}"
        if self.min_days is not None:
            labels["min_days"] = f"En az {age_text(self.min_days, self.min_days)}"
        if self.max_days is not None:
            labels["max_days"] = f"En çok {age_text(self.max_days, self.max_days)}"
        if self.video:
            labels["video"] = "Videolu"
        if self.split:
            labels["split"] = "Tek tek satılan"
        ordered = [key for key in self.order if key in labels] + [key for key in labels if key not in self.order]
        return [(key, labels[key]) for key in ordered]

    def params(self, drop=(), **override):
        """Güncel filtrelerle sorgu metni üretir."""
        data = {}
        simple = {
            "q": self.q,
            "species": self.species.slug if self.species else "",
            "breed": self.breed.slug if self.breed else "",
            "purpose": self.purpose or "",
            "sex": self.sex or "",
            "province": self.province.code if self.province else "",
            "district": str(self.district.pk) if self.district else "",
            "radius_km": self.radius_km or "",
            "video": "1" if self.video else "",
            "split": "1" if self.split else "",
            "sort": self.sort if self.sort != "newest" else "",
        }
        for key in INT_PARAMS:
            value = getattr(self, key)
            simple[key] = "" if value is None else value
        drop = set(drop)
        if "province" in drop:
            drop |= {"district", "radius_km"}
        if "district" in drop:
            drop |= {"radius_km"}
        if "species" in drop:
            drop |= {"breed"}
        for key, value in simple.items():
            if value != "" and key not in drop:
                data[key] = value
        data.update({k: v for k, v in override.items() if v not in ("", None)})
        return urlencode(data)


def search(query, user=None, page_size=None):
    """Arama sonucu: (ilanlar, meta). Varsayılan sıra yeni yayın önce, eşitlikte UUID artan."""
    now = timezone.now()
    qs = public(query.kind, now)
    for word in normalize_tr(query.q).split():
        qs = qs.filter(norm_text__contains=word)
    if query.species:
        qs = qs.filter(species=query.species)
    if query.breed:
        qs = qs.filter(breed=query.breed)
    if query.purpose:
        qs = qs.filter(purpose=query.purpose)
    if query.sex:
        qs = qs.filter(sex=query.sex)
    origin = query.origin()
    if query.radius_km and origin is not None:
        # Yarıçap seçilince il ve ilçe yalnız başlangıç noktasıdır, komşu iller dahil olur.
        qs = qs.filter(district__lat__isnull=False).annotate(distance=distance_expr(origin)).filter(distance__lte=query.radius_km)
    else:
        if query.district:
            qs = qs.filter(district=query.district)
        elif query.province:
            qs = qs.filter(district__province=query.province)
        if origin is not None:
            qs = qs.annotate(distance=distance_expr(origin))
    # Birim fiyat süzgeci yuvarlamadan, çapraz çarpımla yapılır.
    if query.min_price is not None:
        qs = qs.filter(Q(price_mode="unit", amount_kurus__gte=query.min_price) | Q(price_mode="total", amount_kurus__gte=query.min_price * F("qty")))
    if query.max_price is not None:
        qs = qs.filter(Q(price_mode="unit", amount_kurus__lte=query.max_price) | Q(price_mode="total", amount_kurus__lte=query.max_price * F("qty")))
    if query.min_qty is not None:
        qs = qs.filter(qty__gte=query.min_qty)
    if query.max_qty is not None:
        qs = qs.filter(qty__lte=query.max_qty)
    if query.min_days is not None:
        qs = qs.filter(age_max_days__gte=query.min_days)
    if query.max_days is not None:
        qs = qs.filter(age_min_days__lte=query.max_days)
    if query.video:
        qs = qs.filter(Exists(Media.objects.filter(listing=OuterRef("pk"), kind="video", state="ready")))
    if query.split:
        qs = qs.filter(split=True)
    if query.sort == "price_asc":
        qs = qs.annotate(unit_price=UNIT_PRICE).order_by("unit_price", "id")
    elif query.sort == "price_desc":
        qs = qs.annotate(unit_price=UNIT_PRICE).order_by("-unit_price", "id")
    elif query.sort == "distance" and origin is not None:
        qs = qs.order_by("distance", "-published_at", "id")
    else:
        qs = qs.order_by("-published_at", "id")
    size = page_size or settings.PAGE_SIZE
    total = qs.count()
    pages = max(1, math.ceil(total / size))
    page = min(query.page, pages)
    items = decorate(qs.select_related(*RELATED).prefetch_related(READY_MEDIA)[(page - 1) * size : page * size], user)
    return items, {"total": total, "page": page, "pages": pages}


def to_json(listing):
    price = getattr(listing, "price", None) or price_view(listing)
    return {
        "id": str(listing.pk),
        "kind": listing.kind,
        "title": listing.title,
        "url": listing.get_absolute_url(),
        "species": listing.species.slug,
        "breed": listing.breed.slug if listing.breed_id else None,
        "purpose": listing.purpose,
        "sex": listing.sex,
        "qty": listing.qty,
        "age_min_days": listing.age_min_days,
        "age_max_days": listing.age_max_days,
        "split": listing.split,
        "price_mode": listing.price_mode,
        "amount_kurus": listing.amount_kurus,
        "total_kurus": listing.total_kurus,
        "unit_price_text": price["unit"] if price else None,
        "district": listing.district.name if listing.district_id else None,
        "province": listing.district.province.code if listing.district_id else None,
        "published_at": listing.published_at.isoformat() if listing.published_at else None,
        "distance_km": round(listing.distance, 1) if getattr(listing, "distance", None) is not None else None,
    }


# --- tekil kayıt ------------------------------------------------------------


def _base():
    return Listing.objects.select_related(*RELATED).prefetch_related(READY_MEDIA)


def get_public_view(listing_id, kind, user):
    """Detay sayfası için kayıt ve görünüm kipi: full, closed ya da 404."""
    listing = _base().filter(pk=listing_id, kind=kind).first()
    if listing is None or listing.status == DELETED:
        raise NotFound()
    is_owner = user.is_authenticated and listing.owner_id == user.pk
    is_staff = user.is_authenticated and user.is_verified_member and user.role in ("mod", "admin")
    status = listing.effective_status()
    if listing.is_public or is_owner or (is_staff and status in (PENDING, HIDDEN, REJECTED, ACTIVE)):
        mode = "full"
    elif status in (SOLD, FULFILLED, EXPIRED) and listing.owner.status == "active":
        mode = "closed"
    else:
        raise NotFound()
    return listing, mode


def get_owned(listing_id, user):
    listing = _base().filter(pk=listing_id, owner=user).exclude(status=DELETED).first()
    if listing is None:
        raise NotFound()
    return listing


def media_access(media, user):
    """Her görüntü isteğinde ilan erişimi denetlenir."""
    listing = media.listing
    if listing.status == DELETED or media.state != "ready":
        return False
    if listing.is_public:
        return True
    if not user.is_authenticated:
        return False
    if listing.owner_id == user.pk:
        return True
    return user.is_verified_member and user.role in ("mod", "admin") and listing.status in (PENDING, HIDDEN, REJECTED, ACTIVE)


def similar(listing, limit=4):
    """Aynı türden en yakın aktif ilanlar."""
    qs = public(listing.kind).filter(species_id=listing.species_id).exclude(pk=listing.pk)
    if listing.district_id and listing.district.has_coords:
        qs = qs.filter(district__lat__isnull=False).annotate(distance=distance_expr(listing.district)).order_by("distance", "-published_at", "id")
    else:
        qs = qs.order_by("-published_at", "id")
    return qs.select_related(*RELATED).prefetch_related(READY_MEDIA)[:limit]


TABS = [
    ("yayinda", "Yayında", [ACTIVE]),
    ("bekleyen", "Bekleyen", [PENDING]),
    ("taslak", "Taslak", [DRAFT]),
    ("duzeltme", "Düzeltme gereken", [REJECTED]),
    ("kapanan", "Kapanan", [SOLD, FULFILLED, WITHDRAWN, EXPIRED, HIDDEN]),
]


def my_listings(user, tab):
    now = timezone.now()
    qs = Listing.objects.filter(owner=user).exclude(status=DELETED)
    expired_now = Q(status=ACTIVE, expires_at__lte=now)
    counts = {key: 0 for key, _, _ in TABS}
    for status, expires_at in qs.values_list("status", "expires_at"):
        if status == ACTIVE and expires_at and expires_at <= now:
            status = EXPIRED
        for key, _, statuses in TABS:
            if status in statuses:
                counts[key] += 1
    statuses = next((s for key, _, s in TABS if key == tab), [ACTIVE])
    if tab == "kapanan":
        qs = qs.filter(Q(status__in=statuses) | expired_now)
    elif tab == "yayinda":
        qs = qs.filter(status=ACTIVE).exclude(expired_now)
    else:
        qs = qs.filter(status__in=statuses)
    items = decorate(qs.select_related(*RELATED).prefetch_related(READY_MEDIA).order_by("-updated_at")[:100])
    for item in items:
        item.days_left = None
        if item.effective_status(now) == ACTIVE:
            left = item.expires_at - now
            if left <= timedelta(days=3):
                item.days_left = max(1, math.ceil(left.total_seconds() / 86400))
    return items, counts


def favorites(user):
    rows = Favorite.objects.filter(user=user).select_related("listing").order_by("-created_at")
    ids = [row.listing_id for row in rows]
    by_id = {l.pk: l for l in decorate(_base().filter(pk__in=ids).exclude(status=DELETED), user)}
    return [by_id[i] for i in ids if i in by_id]


def compare_items(session):
    ids = []
    for raw in session.get("compare", [])[:3]:
        try:
            ids.append(uuid.UUID(str(raw)))
        except ValueError:
            continue
    by_id = {l.pk: l for l in decorate(_base().filter(pk__in=ids).exclude(status=DELETED))}
    return [by_id[i] for i in ids if i in by_id]


def matches_for(want):
    """Talep sahibine gösterilecek eşleşmeler. Görünürlük ve engel o anda yeniden denetlenir."""
    from apps.messaging.selectors import blocked_ids

    if want.effective_status() != ACTIVE:
        return []
    blocked = blocked_ids(want.owner_id)
    sale_ids = Match.objects.filter(want=want).values_list("sale_id", flat=True)
    sales = public(SALE).filter(pk__in=sale_ids).exclude(owner_id__in=blocked)
    sales = sales.select_related(*RELATED).prefetch_related(READY_MEDIA).order_by("-published_at", "id")
    return decorate([s for s in sales if rules.is_match(want, s)])


def eligible_offers(user, want):
    """Kullanıcının bu talebe teklif edebileceği kendi aktif ilanları."""
    mine = public(SALE).filter(owner=user).select_related(*RELATED)
    return [sale for sale in mine if rules.is_match(want, sale)]
