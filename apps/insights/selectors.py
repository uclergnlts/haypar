"""Pilot ölçümleri. Demo ve test kayıtları hariç tutulur."""

from datetime import timedelta

from django.utils import timezone

from apps.listings import rules
from apps.listings.models import Listing

from .models import Event

WEEK = timedelta(days=7)


def _median_seconds(values):
    values = sorted(values)
    if not values:
        return None
    mid = len(values) // 2
    return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2


def pilot_metrics(now=None):
    now = now or timezone.now()
    live = Listing.objects.filter(is_demo=False, **rules.public_filter(now))
    published = list(
        Listing.objects.filter(is_demo=False, first_published_at__isnull=False).values_list("pk", "first_published_at", "owner_id")
    )
    first_contact = {}
    events = Event.objects.filter(name="thread_started", demo=False, listing_id__isnull=False).values_list("listing_id", "at", "actor_id")
    owners = {pk: owner for pk, _, owner in published}
    for listing_id, at, actor_id in events:
        if owners.get(listing_id) == actor_id:
            continue
        if listing_id not in first_contact or at < first_contact[listing_id]:
            first_contact[listing_id] = at
    observed = [(pk, start) for pk, start, _ in published if start <= now - WEEK]  # yalnız tam 7 gün gözlenenler
    contacted = [pk for pk, start in observed if pk in first_contact and first_contact[pk] <= start + WEEK]
    delays = [(first_contact[pk] - start).total_seconds() for pk, start, _ in published if pk in first_contact and first_contact[pk] >= start]
    median = _median_seconds(delays)
    return {
        "at": now,
        "active_listings": live.count(),
        "sellers": live.filter(kind="sale").values("owner_id").distinct().count(),
        "observed": len(observed),
        "contacted": len(contacted),
        "contact_rate": round(100 * len(contacted) / len(observed), 1) if observed else None,
        "median_hours_to_first_message": round(median / 3600, 1) if median is not None else None,
        "unanswered": len(observed) - len(contacted),
        "empty_searches": Event.objects.filter(name="search_empty", at__gte=now - timedelta(days=30)).count(),
        "targets": {"active_listings": 100, "sellers": 30, "contact_rate": 25},
    }
