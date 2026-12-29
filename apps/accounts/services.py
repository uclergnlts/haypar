"""Üyelik yazma işlemleri ve yetki kuralları."""

import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone

from apps.core import ratelimit
from apps.core.errors import AppError, FieldErrors, RateLimited
from apps.moderation.audit import audit

from .models import OneTimeToken, User

log = logging.getLogger("haypar.accounts")
TOKEN_TTL = {"verify": timedelta(hours=24), "reset": timedelta(minutes=30)}


class MailFailed(AppError):
    status = 503
    code = "mail_failed"
    message = "E-posta şu anda gönderilemedi. Birkaç dakika sonra tekrar dene."


class TokenInvalid(AppError):
    status = 410
    code = "token_invalid"
    message = "Bu bağlantı geçersiz, süresi dolmuş ya da daha önce kullanılmış."


def _hash(raw):
    return hashlib.sha256(raw.encode()).hexdigest()


def _send(to, subject, template, context):
    body = render_to_string(template, {**context, "BRAND": settings.BRAND_NAME, "ORIGIN": settings.PUBLIC_ORIGIN})
    try:
        send_mail(f"{settings.BRAND_NAME} | {subject}", body, settings.FROM_EMAIL, [to])
    except Exception as exc:  # noqa: BLE001 - SMTP hatası kullanıcıya görünür olmalı
        log.error("e-posta gönderilemedi tür=%s hata=%s", template, type(exc).__name__)
        raise MailFailed() from exc


def issue_token(user, purpose):
    raw = secrets.token_urlsafe(32)
    now = timezone.now()
    OneTimeToken.objects.filter(user=user, purpose=purpose, used_at__isnull=True).update(used_at=now)
    OneTimeToken.objects.create(user=user, purpose=purpose, token_hash=_hash(raw), expires_at=now + TOKEN_TTL[purpose])
    return raw


def find_token(raw, purpose, lock=False):
    qs = OneTimeToken.objects.select_related("user")
    if lock:
        qs = qs.select_for_update(of=("self",))
    token = qs.filter(token_hash=_hash(raw), purpose=purpose).first()
    if token is None or token.used_at is not None or token.expires_at <= timezone.now() or token.user.status != "active":
        raise TokenInvalid()
    return token


def send_verification(user, next_path=""):
    if user.verified_at:
        return
    ratelimit.hit("verify_mail", f"user:{user.pk}", "Bir saatte en çok 3 doğrulama e-postası isteyebilirsin.")
    raw = issue_token(user, "verify")
    link = f"{settings.PUBLIC_ORIGIN}/dogrula/{raw}/"
    if next_path:
        from urllib.parse import quote

        link += "?next=" + quote(next_path)
    _send(user.email, "E-posta adresini doğrula", "emails/verify.txt", {"user": user, "link": link})


def register(data, next_path=""):
    """Hesap oluşturur. Adres zaten kayıtlıysa bunu ifşa etmeden sahibine haber verir."""
    existing = User.objects.filter(email=data["email"]).first()
    if existing is not None:
        try:
            ratelimit.hit("verify_mail", f"user:{existing.pk}")
            _send(existing.email, "Kayıt denemesi", "emails/already.txt", {"user": existing})
        except (RateLimited, MailFailed):
            pass
        return None
    user = User.objects.create_user(data["email"], data["password"], display_name=data["display_name"])
    audit(user, "user.register", "user", user.pk, new="active")
    send_verification(user, next_path)
    return user


@transaction.atomic
def verify_email(raw):
    token = find_token(raw, "verify", lock=True)
    now = timezone.now()
    token.used_at = now
    token.save(update_fields=["used_at", "updated_at"])
    user = token.user
    if user.verified_at is None:
        user.verified_at = now
        user.save(update_fields=["verified_at", "updated_at"])
        audit(user, "user.verify", "user", user.pk)
    return user


def login_check(request, email, password):
    ip = ratelimit.client_ip(request)
    email = User.objects.normalize(email)
    ratelimit.peek("login", f"ip:{ip}")
    ratelimit.peek("login", f"acct:{email}")
    user = authenticate(request, email=email, password=password)
    if user is None:
        ratelimit.hit("login", f"ip:{ip}")
        ratelimit.hit("login", f"acct:{email}")
        raise FieldErrors({"password": "E-posta ya da parola hatalı."}, code="bad_credentials")
    return user


def request_reset(email):
    """Hesap var mı yok mu belli etmez."""
    user = User.objects.filter(email=User.objects.normalize(email), status="active").first()
    if user is None:
        return
    try:
        ratelimit.hit("verify_mail", f"reset:{user.pk}")
    except RateLimited:
        return
    raw = issue_token(user, "reset")
    _send(user.email, "Parola yenileme", "emails/reset.txt", {"user": user, "link": f"{settings.PUBLIC_ORIGIN}/sifre-yenile/{raw}/"})


@transaction.atomic
def reset_password(raw, password):
    token = find_token(raw, "reset", lock=True)
    token.used_at = timezone.now()
    token.save(update_fields=["used_at", "updated_at"])
    user = token.user
    user.set_password(password)
    user.save(update_fields=["password", "updated_at"])
    audit(user, "user.password_reset", "user", user.pk)
    return user


def update_profile(user, data):
    for field in ("display_name", "farm_name", "bio", "match_opt_in", "notify_email"):
        setattr(user, field, data[field])
    user.save()
    return user


def _require_password(user, password):
    if not user.check_password(password or ""):
        raise FieldErrors({"password": "Parola hatalı."}, code="bad_password")


@transaction.atomic
def close_account(user, password):
    """Oturumları iptal eder, ilanları yayından alır, iletişimi durdurur."""
    from apps.listings import services as listing_services

    _require_password(user, password)
    locked = User.objects.select_for_update().get(pk=user.pk)
    listing_services.withdraw_all(locked, reason="Hesap kapatıldı")
    locked.status = "closed"
    locked.closed_at = timezone.now()
    locked.set_unusable_password()  # oturum özeti değişir, eski oturumlar düşer
    locked.save()
    OneTimeToken.objects.filter(user=locked, used_at__isnull=True).update(used_at=timezone.now())
    audit(locked, "user.close", "user", locked.pk, old="active", new="closed")


def export_data(user, password):
    """Yalnız ilgili kişinin kendi verileri, parola denetiminden sonra."""
    from apps.listings.models import Favorite, Listing
    from apps.messaging.models import Block, Message, Notification
    from apps.moderation.models import Report

    _require_password(user, password)
    audit(user, "user.export", "user", user.pk)
    iso = lambda value: value.isoformat() if value else None  # noqa: E731
    return {
        "hesap": {
            "e_posta": user.email,
            "gorunen_ad": user.display_name,
            "ciftlik_adi": user.farm_name,
            "tanitim": user.bio,
            "uyelik": iso(user.created_at),
            "dogrulama": iso(user.verified_at),
        },
        "ilanlar": [
            {"id": str(l.pk), "tur": l.kind, "durum": l.status, "baslik": l.title, "aciklama": l.description, "olusturma": iso(l.created_at)}
            for l in Listing.objects.filter(owner=user).exclude(status="deleted")
        ],
        "mesajlarim": [
            {"konusma": str(m.thread_id), "metin": m.body, "tarih": iso(m.created_at)}
            for m in Message.objects.filter(author=user).order_by("created_at")
        ],
        "favoriler": [str(pk) for pk in Favorite.objects.filter(user=user).values_list("listing_id", flat=True)],
        "engellediklerim": [str(pk) for pk in Block.objects.filter(blocker=user).values_list("blocked_id", flat=True)],
        "sikayetlerim": [
            {"neden": r.reason, "not": r.note, "durum": r.status, "tarih": iso(r.created_at)} for r in Report.objects.filter(reporter=user)
        ],
        "bildirimler": [{"tur": n.type, "tarih": iso(n.created_at)} for n in Notification.objects.filter(user=user)],
    }


def purge_closed(now=None):
    """Saklama süresi dolan kapalı hesapları anonimleştirir. Açık itirazı olanlara dokunmaz."""
    from apps.listings import media as media_store
    from apps.listings.models import Favorite, Listing
    from apps.messaging.models import Block, Message, Notification
    from apps.moderation.models import Appeal

    now = now or timezone.now()
    limit = now - timedelta(days=settings.RETENTION_DAYS)
    count = 0
    users = User.objects.filter(status="closed", closed_at__lte=limit).exclude(email__endswith="@anon.invalid")
    for user in users:
        if Appeal.objects.filter(user=user, status="open").exists():
            continue
        with transaction.atomic():
            for listing in Listing.objects.filter(owner=user):
                media_store.delete_listing_files(listing)
                listing.delete()
            Message.objects.filter(author=user).update(body="(silindi)")
            Favorite.objects.filter(user=user).delete()
            Block.objects.filter(blocker=user).delete()
            Notification.objects.filter(user=user).delete()
            OneTimeToken.objects.filter(user=user).delete()
            user.email = f"closed-{user.pk}@anon.invalid"
            user.display_name = "Kapatılmış hesap"
            user.farm_name = user.bio = ""
            user.save()
            audit(None, "user.anonymize", "user", user.pk)
        count += 1
    return count
