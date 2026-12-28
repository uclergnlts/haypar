"""Sohbet ve bildirim okumaları. Sohbet yalnız katılımcılara açıktır."""

from django.db.models import Count, OuterRef, Q, Subquery

from apps.core.errors import NotFound
from apps.listings.models import ACTIVE, WANT

from .models import Block, Message, Notification, Thread


def unread_counts(user):
    messages = Message.objects.filter(Q(thread__owner=user) | Q(thread__initiator=user), read_at__isnull=True).exclude(author=user).count()
    notifications = Notification.objects.filter(user=user, read_at__isnull=True).count()
    return messages, notifications


def blocked_ids(user_id):
    """İki yönde de engel ilişkisi olan kullanıcı kimlikleri."""
    ids = set()
    for blocker, blocked in Block.objects.filter(Q(blocker_id=user_id) | Q(blocked_id=user_id)).values_list("blocker_id", "blocked_id"):
        ids.add(blocked if blocker == user_id else blocker)
    return ids


def is_blocked(a_id, b_id):
    return Block.objects.filter(Q(blocker_id=a_id, blocked_id=b_id) | Q(blocker_id=b_id, blocked_id=a_id)).exists()


def _threads(user):
    return Thread.objects.filter(Q(owner=user) | Q(initiator=user)).select_related(
        "listing__species", "listing__owner", "initiator", "owner", "offer_listing__species", "offer_listing__owner"
    )


def threads_for(user):
    last = Message.objects.filter(thread=OuterRef("pk")).order_by("-created_at", "-id")
    threads = (
        _threads(user)
        .annotate(
            unread=Count("messages", filter=Q(messages__read_at__isnull=True) & ~Q(messages__author=user)),
            last_body=Subquery(last.values("body")[:1]),
        )
        .order_by("-last_at", "id")[:200]
    )
    for thread in threads:
        thread.partner = thread.other(user)
    return threads


def get_thread(user, thread_id):
    thread = _threads(user).filter(pk=thread_id).first()
    if thread is None:
        raise NotFound()
    thread.partner = thread.other(user)
    return thread


def find_thread(user, listing):
    return Thread.objects.filter(listing=listing, initiator=user).first()


def readonly_reason(thread):
    """Konuşma yazmaya kapalıysa nedenini döndürür, açıksa None."""
    listing = thread.listing
    if thread.owner.status != "active" or thread.initiator.status != "active":
        return "Karşı taraf artık üye değil. Konuşma salt okunur."
    if listing.effective_status() != ACTIVE or not listing.species.enabled:
        return "Bu ilan yayında değil. Konuşma salt okunur."
    if listing.kind == WANT:
        offer = thread.offer_listing
        if offer is None or offer.effective_status() != ACTIVE:
            return "Teklif edilen ilan yayında değil. Konuşma salt okunur."
    if is_blocked(thread.owner_id, thread.initiator_id):
        return "Bu kullanıcıyla iletişim kapalı."
    return None


def messages(thread, after_id=None, before_id=None, limit=50):
    """İlk açılışta son 50, after_id sonrası en eski 50, before_id ile geçmiş."""
    qs = Message.objects.filter(thread=thread)
    if after_id:
        pivot = qs.filter(pk=after_id).values_list("created_at", "id").first()
        if pivot is None:
            raise NotFound("after_id bu konuşmada yok.", code="bad_after_id")
        qs = qs.filter(Q(created_at__gt=pivot[0]) | Q(created_at=pivot[0], id__gt=pivot[1]))
        return list(qs.order_by("created_at", "id")[:limit])
    if before_id:
        pivot = qs.filter(pk=before_id).values_list("created_at", "id").first()
        if pivot is None:
            raise NotFound("before_id bu konuşmada yok.", code="bad_before_id")
        qs = qs.filter(Q(created_at__lt=pivot[0]) | Q(created_at=pivot[0], id__lt=pivot[1]))
    return list(reversed(qs.order_by("-created_at", "-id")[:limit]))


def message_json(message, user):
    return {
        "id": str(message.pk),
        "body": message.body,
        "mine": message.author_id == user.pk,
        "created_at": message.created_at.isoformat(),
        "read": message.read_at is not None,
    }


def notifications(user, limit=100):
    """Okunmamışlar önce."""
    unread = list(Notification.objects.filter(user=user, read_at__isnull=True).order_by("-created_at")[:limit])
    read = list(Notification.objects.filter(user=user, read_at__isnull=False).order_by("-created_at")[: max(0, limit - len(unread))])
    return unread + read
