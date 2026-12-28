"""Sözlük okumaları. Küçük ve seyrek değişen tablolar süreç içinde kısa süre önbelleklenir."""

import time

from .models import Breed, District, Province, Species

_cache = {}
TTL = 60


def _cached(key, loader):
    hit = _cache.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < TTL:
        return hit[1]
    value = loader()
    _cache[key] = (now, value)
    return value


def clear_cache():
    _cache.clear()


def species_list():
    return _cached("species", lambda: list(Species.objects.filter(enabled=True)))


def all_breeds():
    return _cached("breeds", lambda: list(Breed.objects.filter(enabled=True, species__enabled=True).select_related("species")))


def breeds_of(species):
    return [b for b in all_breeds() if b.species_id == species.pk]


def provinces():
    return _cached("provinces", lambda: list(Province.objects.all()))


def provinces_with_districts():
    """İlçe verisi yüklenmiş iller. İlan yeri yalnız bunlardan seçilebilir."""
    ids = _cached("province_ids", lambda: set(District.objects.values_list("province_id", flat=True)))
    return [p for p in provinces() if p.pk in ids]


def all_districts():
    return _cached("districts", lambda: list(District.objects.select_related("province")))


def districts_of(province):
    return [d for d in all_districts() if d.province_id == province.pk]
