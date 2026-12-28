from apps.listings.models import HIDDEN, PENDING, Listing, Media

from .models import Appeal, Audit, Report

RELATED = ("owner", "species", "breed", "district__province")


def pending(price_only=False):
    """En eski bekleyen önce."""
    qs = Listing.objects.filter(status=PENDING).select_related(*RELATED).order_by("updated_at", "id")
    items = list(qs[:200])
    if price_only:
        items = [l for l in items if any(f.startswith("price_") for f in l.review_flags)]
    return items


def hidden():
    return Listing.objects.filter(status=HIDDEN).select_related(*RELATED).order_by("-updated_at")[:100]


def review_item(listing_id):
    listing = Listing.objects.select_related(*RELATED).filter(pk=listing_id).exclude(status="deleted").first()
    if listing is None:
        return None, []
    return listing, list(Media.objects.filter(listing=listing).order_by("position"))


def open_reports():
    return Report.objects.filter(status="open").select_related("reporter", "listing__owner", "message__author").order_by("created_at")[:200]


def open_appeals():
    return Appeal.objects.filter(status="open").select_related("user", "listing").order_by("created_at")[:200]


def history(limit=200):
    """Kim, ne zaman, neyi, neden. Aktör adı tek sorguyla eklenir."""
    from apps.accounts.models import User

    rows = list(Audit.objects.order_by("-created_at")[:limit])
    names = dict(User.objects.filter(pk__in={r.actor_id for r in rows if r.actor_id}).values_list("pk", "display_name"))
    for row in rows:
        row.actor_name = names.get(row.actor_id, "Sistem" if row.actor_id is None else "Silinmiş hesap")
    return rows
