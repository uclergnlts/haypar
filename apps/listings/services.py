"""İlan yazma işlemleri. Durum makinesi, sürüm denetimi ve yetki burada uygulanır."""

from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.errors import BadRequest, Conflict, FieldErrors, Forbidden, NotFound
from apps.core.money import MoneyError, parse_tl
from apps.core.text import CONTACT_FLAGS, normalize_tr, slugify_tr
from apps.insights.services import enqueue, record_event
from apps.moderation.audit import audit

from . import media as store
from . import rules
from .models import (
    ACTIVE,
    DELETED,
    DRAFT,
    EXPIRED,
    FULFILLED,
    HIDDEN,
    PENDING,
    REJECTED,
    SALE,
    SOLD,
    WANT,
    WITHDRAWN,
    Favorite,
    Listing,
    Media,
)  # fmt: skip

EDITABLE = {DRAFT, ACTIVE, REJECTED, PENDING, EXPIRED, WITHDRAWN}
OWNER_ACTIONS = {
    "submit": ({DRAFT, REJECTED, EXPIRED, WITHDRAWN}, PENDING),
    "withdraw": ({ACTIVE, PENDING}, WITHDRAWN),
    "sold": ({ACTIVE}, SOLD),
    "fulfilled": ({ACTIVE}, FULFILLED),
    "delete": ({DRAFT, REJECTED, WITHDRAWN, EXPIRED, SOLD, FULFILLED}, DELETED),
}
MOD_ACTIONS = {
    "approve": ({PENDING}, ACTIVE),
    "reject": ({PENDING}, REJECTED),
    "hide": ({ACTIVE, PENDING}, HIDDEN),
    "review": ({HIDDEN}, PENDING),
}
CLOSED = {SOLD, FULFILLED, WITHDRAWN, EXPIRED, HIDDEN, DELETED}
MAX_DRAFTS = 30


def _require_member(user):
    if not user.is_authenticated or not user.is_verified_member:
        raise Forbidden("Önce e-posta adresini doğrulamalısın.", code="unverified")


def _lock(listing_id, version=None, owner=None):
    """Satırı kilitler, sahipliği ve beklenen sürümü denetler, süresi geçmişse kapatır."""
    listing = (
        Listing.objects.select_for_update(of=("self",))
        .select_related("owner", "species", "breed", "district__province")
        .filter(pk=listing_id)
        .first()
    )
    if listing is None or listing.status == DELETED:
        raise NotFound()
    if owner is not None and listing.owner_id != owner.pk:
        raise NotFound()
    if version is not None and listing.version != version:
        raise Conflict("Bu kayıt başka bir yerde değişti. Güncel hâlini yükleyip tekrar dene.", code="stale_version")
    if listing.effective_status() == EXPIRED and listing.status == ACTIVE:
        _set_status(listing, EXPIRED, None, "listing.expire")
    return listing


def _set_status(listing, new, actor, action, reason=""):
    old = listing.status
    listing.status = new
    listing.version += 1
    if new in CLOSED:
        listing.closed_at = timezone.now()
    listing.save()
    audit(actor, action, "listing", listing.pk, old, new, reason)
    if new != ACTIVE and old == ACTIVE:
        enqueue("listings.match", f"match:{listing.pk}:{listing.version}", {"listing_id": str(listing.pk)})


def _touch(listing, actor, action="listing.edit"):
    """Düzenleme kaydı: yayındaki ya da bekleyen ilan taslağa döner, sürüm artar."""
    listing.slug = slugify_tr(listing.title) if listing.title else ""
    parts = [listing.title, listing.species.title, listing.breed.title if listing.breed_id else ""]
    if listing.district_id:
        parts += [listing.district.name, listing.district.province.name]
    listing.norm_text = normalize_tr(" ".join(parts))
    if listing.status != DRAFT:
        _set_status(listing, DRAFT, actor, action)
    else:
        listing.version += 1
        listing.save()


def _editable(listing):
    if listing.status not in EDITABLE:
        raise Conflict("Bu ilan şu anki durumunda düzenlenemez.", code="not_editable")


def _apply_animal(listing, data):
    listing.species = data["species"]
    listing.breed = data["breed_obj"]
    listing.purpose, listing.sex, listing.qty = data["purpose"], data["sex"], data["qty"]
    listing.age_min_days, listing.age_max_days = data["age_min_days"], data["age_max_days"]
    listing.attrs = data["attrs"]
    if listing.qty == 1 or listing.kind == WANT:
        listing.split, listing.price_mode = False, "unit"


@transaction.atomic
def create_draft(user, kind, data):
    """İlk geçerli adımda taslak oluşturur."""
    _require_member(user)
    if kind not in (SALE, WANT):
        raise BadRequest("kind sale ya da want olmalı.", code="bad_kind")
    if Listing.objects.filter(owner=user, status=DRAFT).count() >= MAX_DRAFTS:
        raise FieldErrors({"__all__": "Çok fazla taslağın var. Önce eski taslaklarını sil."})
    listing = Listing(owner=user, kind=kind, status=DRAFT, completed_step=1, is_demo=user.is_demo)
    _apply_animal(listing, data)
    listing.norm_text = normalize_tr(listing.species.title)
    listing.save()
    audit(user, "listing.create", "listing", listing.pk, new=DRAFT)
    return listing


@transaction.atomic
def save_step(user, listing_id, step, version, data):
    """Bir adımın izinli alanlarını kaydeder. `data` ilgili formun temiz verisidir."""
    _require_member(user)
    listing = _lock(listing_id, version, owner=user)
    _editable(listing)
    if step > listing.completed_step + 1:
        raise Conflict("Önce önceki adımları tamamla.", code="step_locked")
    if step == 1:
        _apply_animal(listing, data)
    elif step == 2:
        listing.split, listing.price_mode = data["split"], data["price_mode"]
        listing.amount_kurus, listing.district = data["amount"], data["district"]
        listing.radius_km = data.get("radius_km") if listing.kind == WANT else None
    elif step == 3:
        listing.title, listing.description = data["title"], data["description"]
        if listing.kind == SALE and not listing.media.exclude(state="failed").filter(kind="image").exists():
            raise FieldErrors({"media": "En az bir fotoğraf ekle."})
    else:
        raise BadRequest("adim 1, 2 ya da 3 olmalı.", code="bad_step")
    listing.completed_step = max(listing.completed_step, step)
    _touch(listing, user)
    return listing


@transaction.atomic
def add_media(user, listing_id, version, upload):
    _require_member(user)
    listing = _lock(listing_id, version, owner=user)
    _editable(listing)
    if listing.kind != SALE:
        raise FieldErrors({"file": "Alım talebine fotoğraf ya da video eklenmez."})
    if upload is None:
        raise FieldErrors({"file": "Bir dosya seç."})
    kind, error = store.check_upload(upload)
    if error:
        raise FieldErrors({"file": error})
    current = list(listing.media.all())
    if kind == "image" and sum(1 for m in current if m.kind == "image") >= 10:
        raise FieldErrors({"file": "En çok 10 fotoğraf ekleyebilirsin."})
    if kind == "video" and any(m.kind == "video" for m in current):
        raise FieldErrors({"file": "En çok bir video ekleyebilirsin."})
    media = Media.objects.create(
        listing=listing,
        kind=kind,
        position=max((m.position for m in current), default=-1) + 1,
        private_key=store.new_key(),
        source_key=store.save_to_quarantine(upload),
        bytes=upload.size,
        alt=f"{listing.species.title} {'fotoğrafı' if kind == 'image' else 'videosu'}",
    )
    enqueue("media.process", f"media:{media.pk}", {"media_id": str(media.pk)})
    _touch(listing, user, "listing.media_add")
    return listing, media


@transaction.atomic
def edit_media(user, listing_id, version, remove_id=None, media_ids=None):
    """Bir medyayı kaldırır ya da sırayı değiştirir. Başka ilanın medyası reddedilir."""
    _require_member(user)
    listing = _lock(listing_id, version, owner=user)
    _editable(listing)
    current = {m.pk: m for m in listing.media.all()}
    if remove_id is not None:
        media = current.pop(remove_id, None)
        if media is None:
            raise NotFound("Bu dosya bu ilana ait değil.", code="media_not_found")
        store.delete_files(media)
        media.delete()
        order = [m.pk for m in sorted(current.values(), key=lambda m: m.position)]
    elif media_ids is not None:
        if len(set(media_ids)) != len(media_ids) or set(media_ids) != set(current):
            raise NotFound("Sıralama listesi bu ilanın dosyalarıyla eşleşmiyor.", code="media_not_found")
        order = list(media_ids)
    else:
        raise BadRequest("remove_id ya da media_ids gerekli.", code="missing_media_action")
    for index, pk in enumerate(order):
        if current[pk].position != index:
            Media.objects.filter(pk=pk).update(position=index)
    _touch(listing, user, "listing.media_edit")
    return listing


@transaction.atomic
def change_status(user, listing_id, version, action, data=None):
    """Sahibin durum işlemleri: submit, withdraw, sold, fulfilled, delete."""
    _require_member(user)
    data = data or {}
    if action not in OWNER_ACTIONS:
        raise BadRequest("Bilinmeyen işlem.", code="bad_action")
    listing = _lock(listing_id, version, owner=user)
    allowed, target = OWNER_ACTIONS[action]
    wrong_kind = (action == "sold" and listing.kind != SALE) or (action == "fulfilled" and listing.kind != WANT)
    if listing.status not in allowed or wrong_kind:
        raise Conflict("İlan bu işleme uygun durumda değil.", code="invalid_transition")
    if action == "submit":
        _check_submission(user, listing, data)
        listing.rules_version = settings.RULES_VERSION
        listing.accepted_at = timezone.now()
        listing.review_flags = sorted(set(rules.text_flags(listing)) | set(rules.price_flags(listing)))
        listing.reject_reason = listing.reject_field = ""
        listing.completed_step = 4
        record_event("listing_submitted", listing, user)
    if action == "delete":
        for media in listing.media.all():
            store.delete_files(media)
            media.delete()
    _set_status(listing, target, user, f"listing.{action}")
    return listing


def _check_submission(user, listing, data):
    errors = rules.full_errors(listing, list(listing.media.all()))
    if errors:
        raise FieldErrors(errors)
    confirm = {}
    if not data.get("accepted_info"):
        confirm["accepted_info"] = "Bilgilerin doğru olduğunu onaylamalısın."
    if not data.get("accepted_rules"):
        confirm["accepted_rules"] = "Yayın kurallarını okuduğunu onaylamalısın."
    if rules.price_flags(listing):
        try:
            repeated = parse_tl(data.get("price_confirm") or "")
        except MoneyError:
            repeated = None
        if repeated != listing.amount_kurus:
            confirm["price_confirm"] = "Fiyat benzer ilanlardan çok farklı görünüyor. Doğruysa aynı tutarı buraya tekrar yaz."
    open_count = (
        Listing.objects.filter(owner=user)
        .filter(status__in=[PENDING, ACTIVE])
        .exclude(pk=listing.pk)
        .exclude(status=ACTIVE, expires_at__lte=timezone.now())
        .count()
    )
    if open_count >= settings.MAX_OPEN_LISTINGS:
        confirm["__all__"] = f"En çok {settings.MAX_OPEN_LISTINGS} yayında ya da incelemede ilanın olabilir."
    if confirm:
        raise FieldErrors(confirm)


@transaction.atomic
def moderate(actor, listing_id, version, action, reason="", field=""):
    """Moderatör işlemleri: approve, reject, hide, review. Kendi ilanını kimse inceleyemez."""
    from apps.messaging.services import notify

    if not actor.is_authenticated or not actor.is_verified_member or actor.role not in ("mod", "admin"):
        raise Forbidden()
    if action not in MOD_ACTIONS:
        raise BadRequest("Bilinmeyen işlem.", code="bad_action")
    listing = _lock(listing_id, version)
    if listing.owner_id == actor.pk:
        raise Forbidden("Kendi ilanını inceleyemezsin.", code="own_listing")
    allowed, target = MOD_ACTIONS[action]
    if listing.status not in allowed:
        raise Conflict("İlan bu işleme uygun durumda değil.", code="invalid_transition")
    reason = (reason or "").strip()
    if action == "approve":
        errors = rules.full_errors(listing, list(listing.media.all()))
        if errors:
            raise FieldErrors({"reason": "İlan eksik, onaylanamaz: " + " ".join(errors.values())})
        if rules.has_contact_flags(listing):
            raise FieldErrors({"reason": "Metinde iletişim ya da ödeme bilgisi var. Düzeltilmeden onaylanamaz, gerekçeyle reddet."})
        if rules.price_flags(listing) and not reason:
            raise FieldErrors({"reason": "Fiyat uyarısı olan ilanı onaylamak için gerekçe yaz."})
        now = timezone.now()
        listing.published_at = now
        listing.expires_at = now + timedelta(days=settings.LISTING_TTL_DAYS)
        listing.first_published_at = listing.first_published_at or now
        listing.closed_at = None
        listing.review_flags = [f for f in listing.review_flags if f not in CONTACT_FLAGS]
    elif not reason:
        raise FieldErrors({"reason": "Gerekçe yaz."})
    if action == "reject":
        valid_fields = {key for key, _ in rules.REJECT_FIELDS}
        listing.reject_reason = reason[:500]
        listing.reject_field = field if field in valid_fields else ""
    _set_status(listing, target, actor, f"listing.{action}", reason)
    if action == "approve":
        enqueue("listings.match", f"match:{listing.pk}:{listing.version}", {"listing_id": str(listing.pk)})
        record_event("listing_published", listing, listing.owner)
        notify(listing.owner, "approved", listing.pk, f"approved:{listing.pk}:{listing.version}")
    elif action == "reject":
        notify(listing.owner, "rejected", listing.pk, f"rejected:{listing.pk}:{listing.version}")
    elif action == "hide":
        notify(listing.owner, "hidden", listing.pk, f"hidden:{listing.pk}:{listing.version}")
    return listing


def withdraw_all(user, reason):
    """Hesap kapanırken açık ilanları geri çeker."""
    for listing in Listing.objects.select_for_update().filter(owner=user, status__in=[ACTIVE, PENDING]):
        _set_status(listing, WITHDRAWN, user, "listing.withdraw", reason)


def hide_all(user, actor, reason):
    """Askıya alınan hesabın yayındaki ilanlarını gizler. Geri açma otomatik yayınlamaz."""
    for listing in Listing.objects.select_for_update().filter(owner=user, status__in=[ACTIVE, PENDING]):
        _set_status(listing, HIDDEN, actor, "listing.hide", reason)


def expire_due(now=None):
    """Süresi dolan aktif ilanları kapatır. Worker durmuşsa okuma tarafı yine süzer."""
    now = now or timezone.now()
    ids = list(Listing.objects.filter(status=ACTIVE, expires_at__lte=now).values_list("pk", flat=True)[:500])
    done = 0
    for pk in ids:
        with transaction.atomic():
            listing = Listing.objects.select_for_update().filter(pk=pk, status=ACTIVE, expires_at__lte=now).first()
            if listing:
                _set_status(listing, EXPIRED, None, "listing.expire")
                done += 1
    return done


def set_favorite(user, listing_id, enabled):
    """Aynı istek aynı sonucu verir."""
    _require_member(user)
    if not enabled:
        Favorite.objects.filter(user=user, listing_id=listing_id).delete()
        return False
    listing = Listing.objects.filter(pk=listing_id, **rules.public_filter()).first()
    if listing is None:
        raise NotFound()
    if listing.owner_id == user.pk:
        raise FieldErrors({"enabled": "Kendi ilanını favoriye ekleyemezsin."})
    Favorite.objects.get_or_create(user=user, listing=listing)
    return True


COMPARE_KEY = "compare"


def set_compare(session, listing_id, enabled):
    """Oturumda en çok üç aynı tür ilan tutar."""
    ids = [str(i) for i in session.get(COMPARE_KEY, [])]
    key = str(listing_id)
    if not enabled:
        ids = [i for i in ids if i != key]
    elif key not in ids:
        listing = Listing.objects.filter(pk=listing_id, kind=SALE, **rules.public_filter()).first()
        if listing is None:
            raise NotFound()
        existing = list(Listing.objects.filter(pk__in=ids).values_list("species_id", flat=True))
        if existing and any(species != listing.species_id for species in existing):
            raise FieldErrors({"listing_id": "Önce mevcut karşılaştırmayı temizle. Yalnız aynı tür ilanlar karşılaştırılır."}, code="compare_species")
        if len(ids) >= 3:
            raise FieldErrors({"listing_id": "En çok üç ilan karşılaştırabilirsin."}, code="compare_full")
        ids.append(key)
    session[COMPARE_KEY] = ids
    return ids
