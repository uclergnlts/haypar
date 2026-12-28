"""Talep ve satılık ilan eşleştirme. Tekrarlı çalıştırma zararsızdır."""

from django.db import transaction

from apps.messaging.selectors import blocked_ids
from apps.messaging.services import notify

from . import rules
from .models import SALE, WANT, Listing, Match

RELATED = ("owner", "species", "breed", "district")


@transaction.atomic
def recompute(listing_id):
    """Bir ilanın eşleşmelerini iki yönde yeniden hesaplar."""
    listing = Listing.objects.select_related(*RELATED).filter(pk=listing_id).first()
    if listing is None:
        return 0
    side = "want" if listing.kind == WANT else "sale"
    current = Match.objects.filter(**{side: listing})
    if not listing.is_public:
        current.delete()
        return 0
    other_kind = SALE if listing.kind == WANT else WANT
    candidates = (
        Listing.objects.filter(kind=other_kind, species_id=listing.species_id, purpose=listing.purpose, **rules.public_filter())
        .exclude(owner_id=listing.owner_id)
        .exclude(owner_id__in=blocked_ids(listing.owner_id))
        .select_related(*RELATED)
    )
    keep = []
    for other in candidates:
        want, sale = (listing, other) if listing.kind == WANT else (other, listing)
        if not rules.is_match(want, sale):
            continue
        match, created = Match.objects.update_or_create(
            want=want, sale=sale, defaults={"want_version": want.version, "sale_version": sale.version}
        )
        keep.append(match.pk)
        if created and want.owner.match_opt_in:
            # Eşleşen çift başına yalnız ilk kez bildirim.
            notify(want.owner, "match", want.pk, f"match:{want.pk}:{sale.pk}")
    current.exclude(pk__in=keep).delete()
    return len(keep)
