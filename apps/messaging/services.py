"""Mesaj, engelleme ve bildirim yazma işlemleri."""

import uuid

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.core import ratelimit
from apps.core.errors import BadRequest, Conflict, FieldErrors, Forbidden, NotFound
from apps.core.text import clean_block
from apps.insights.services import record_event
from apps.listings import rules
from apps.listings.models import SALE, WANT, Listing
from apps.moderation.audit import audit

from . import selectors
from .models import Block, Message, Notification, Thread


def notify(user, type_, object_id, event_key, reopen=False):
    """Kullanıcı+olay başına tek bildirim. reopen ile aynı bildirim yeniden okunmamış olur."""
    if user.status != "active":
        return None
    row, created = Notification.objects.get_or_create(user=user, event_key=event_key[:120], defaults={"type": type_, "object_id": object_id})
    if not created and reopen and row.read_at is not None:
        Notification.objects.filter(pk=row.pk).update(read_at=None, emailed_at=None, created_at=timezone.now(), type=type_)
    return row


def _clean_body(body):
    text = clean_block(body if isinstance(body, str) else "")
    if not text:
        raise FieldErrors({"body": "Mesaj yaz."})
    if len(text) > 1500:
        raise FieldErrors({"body": "Mesaj en çok 1500 karakter olabilir."})
    return text


def _member(user):
    if not user.is_authenticated or not user.is_verified_member:
        raise Forbidden("Önce e-posta adresini doğrulamalısın.", code="unverified")


def _client_uuid(value):
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise BadRequest("client_uuid geçerli bir UUID olmalı.", code="bad_client_uuid") from exc


def _existing(user, client_uuid, body, thread=None):
    """Aynı client_uuid aynı içerikle tekrar gelirse eski mesajı döndürür, farklıysa 409."""
    old = Message.objects.filter(author=user, client_uuid=client_uuid).first()
    if old is None:
        return None
    if old.body != body or (thread is not None and old.thread_id != thread.pk):
        raise Conflict("Bu istek kimliği başka bir mesajda kullanıldı.", code="client_uuid_reused")
    return old


def _create_message(thread, user, body, client_uuid):
    try:
        with transaction.atomic():
            message = Message.objects.create(thread=thread, author=user, body=body, client_uuid=client_uuid)
    except IntegrityError:
        old = _existing(user, client_uuid, body, thread)
        if old is None:
            raise
        return old, False
    Thread.objects.filter(pk=thread.pk).update(last_at=message.created_at, updated_at=message.created_at)
    return message, True


@transaction.atomic
def start(user, listing_id, body, client_uuid, offer_listing_id=None):
    """İlana ilk mesajı gönderir. Konuşmayı bulur ya da ilk mesajla birlikte oluşturur."""
    _member(user)
    body = _clean_body(body)
    client_uuid = _client_uuid(client_uuid)
    listing = Listing.objects.select_related("owner", "species", "breed", "district").filter(pk=listing_id, **rules.public_filter()).first()
    if listing is None:
        raise NotFound()
    if listing.owner_id == user.pk:
        raise FieldErrors({"body": "Kendi ilanına mesaj gönderemezsin."}, code="self_message")
    if selectors.is_blocked(user.pk, listing.owner_id):
        raise Forbidden("Bu kullanıcıyla iletişim kapalı.", code="blocked")
    thread = Thread.objects.filter(listing=listing, initiator=user).first()
    offer = None
    if listing.kind == WANT:
        if thread is not None and (offer_listing_id is None or thread.offer_listing_id != offer_listing_id):
            error = Conflict("Bu talep için zaten bir teklif konuşman var. Oradan devam et.", code="offer_exists")
            error.thread_id = thread.pk
            raise error
        if thread is None:
            offer = _valid_offer(user, listing, offer_listing_id)
    elif offer_listing_id is not None:
        raise FieldErrors({"offer_listing_id": "Satılık ilana teklif ilanı eklenmez."})
    old = _existing(user, client_uuid, body, thread)
    if old is not None:
        return old.thread, old, False
    ratelimit.hit("message", f"user:{user.pk}", "Dakikada en çok 30 mesaj gönderebilirsin.")
    created = thread is None
    if created:
        ratelimit.hit("new_thread", f"user:{user.pk}", "Bugün yeni konuşma sınırına ulaştın. Yarın tekrar dene.")
        try:
            with transaction.atomic():
                thread = Thread.objects.create(
                    listing=listing, initiator=user, owner=listing.owner, offer_listing=offer, last_at=timezone.now()
                )
            record_event("thread_started", listing, user)
        except IntegrityError:  # aynı anda gelen ikinci istek
            thread = Thread.objects.get(listing=listing, initiator=user)
            created = False
    else:
        reason = selectors.readonly_reason(thread)
        if reason:
            raise Conflict(reason, code="thread_readonly")
    message, _ = _create_message(thread, user, body, client_uuid)
    notify(listing.owner, "offer" if listing.kind == WANT else "message", thread.pk, f"thread:{thread.pk}", reopen=True)
    return thread, message, created


def _valid_offer(user, want, offer_listing_id):
    """Teklif gönderilirken eşleşme yeniden doğrulanır."""
    if offer_listing_id is None:
        raise FieldErrors({"offer_listing_id": "Teklif etmek için uygun ilanlarından birini seç."})
    offer = (
        Listing.objects.select_related("owner", "species", "breed", "district")
        .filter(pk=offer_listing_id, owner=user, kind=SALE, **rules.public_filter())
        .first()
    )
    if offer is None or not rules.is_match(want, offer):
        raise FieldErrors({"offer_listing_id": "Bu ilan talebe uygun değil. Yalnız kendi yayındaki ve talebe uyan ilanını teklif edebilirsin."})
    return offer


@transaction.atomic
def post(user, thread_id, body, client_uuid):
    _member(user)
    body = _clean_body(body)
    client_uuid = _client_uuid(client_uuid)
    thread = selectors.get_thread(user, thread_id)
    old = _existing(user, client_uuid, body, thread)
    if old is not None:
        return old, False
    reason = selectors.readonly_reason(thread)
    if reason:
        raise Conflict(reason, code="thread_readonly")
    ratelimit.hit("message", f"user:{user.pk}", "Dakikada en çok 30 mesaj gönderebilirsin.")
    message, created = _create_message(thread, user, body, client_uuid)
    if created:
        notify(thread.partner, "message", thread.pk, f"thread:{thread.pk}", reopen=True)
    return message, created


def mark_read(user, thread_id, through_id):
    """through_id dahil karşı tarafın mesajlarını okundu yapar."""
    thread = selectors.get_thread(user, thread_id)
    pivot = Message.objects.filter(thread=thread, pk=through_id).values_list("created_at", "id").first()
    if pivot is None:
        raise NotFound("through_id bu konuşmada yok.", code="bad_through_id")
    now = timezone.now()
    count = (
        Message.objects.filter(thread=thread, read_at__isnull=True)
        .exclude(author=user)
        .filter(Q(created_at__lt=pivot[0]) | Q(created_at=pivot[0], id__lte=pivot[1]))
        .update(read_at=now)
    )
    Notification.objects.filter(user=user, event_key=f"thread:{thread.pk}", read_at__isnull=True).update(read_at=now)
    return count


def set_block(user, target_id, enabled):
    """Engelleme iki yönlü yeni iletişimi ve eşleşmeyi kapatır."""
    from apps.accounts.models import User
    from apps.listings.models import Match

    _member(user)
    if target_id == user.pk:
        raise FieldErrors({"enabled": "Kendini engelleyemezsin."}, code="self_block")
    if not enabled:
        deleted, _ = Block.objects.filter(blocker=user, blocked_id=target_id).delete()
        if deleted:
            audit(user, "block.remove", "user", target_id)
        return False
    if not User.objects.filter(pk=target_id).exists():
        raise NotFound()
    _, created = Block.objects.get_or_create(blocker=user, blocked_id=target_id)
    if created:
        audit(user, "block.add", "user", target_id)
        Match.objects.filter(Q(want__owner=user, sale__owner_id=target_id) | Q(want__owner_id=target_id, sale__owner=user)).delete()
    return True


def mark_notifications(user, notification_id=None, everything=False):
    qs = Notification.objects.filter(user=user, read_at__isnull=True)
    if not everything:
        if notification_id is None:
            raise BadRequest("id ya da all gerekli.", code="missing_id")
        qs = qs.filter(pk=notification_id)
    return qs.update(read_at=timezone.now())
