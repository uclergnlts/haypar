"""Şikâyet, itiraz ve hesap yaptırımı işlemleri."""

from django.db import IntegrityError, transaction

from apps.accounts.models import User
from apps.core import ratelimit
from apps.core.errors import BadRequest, Conflict, FieldErrors, Forbidden, NotFound
from apps.core.text import clean_block
from apps.listings import rules
from apps.listings import services as listing_services
from apps.listings.models import HIDDEN, Listing
from apps.messaging.models import Message
from apps.messaging.services import notify

from .audit import audit
from .models import REASONS, Appeal, Audit, Report


def _staff(actor, admin=False):
    if not actor.is_authenticated or not actor.is_verified_member or actor.role not in ("mod", "admin"):
        raise Forbidden()
    if admin and actor.role != "admin":
        raise Forbidden("Bu işlem yalnız yöneticiye açık.")


def _reason(text):
    text = clean_block(text or "")[:500]
    if not text:
        raise FieldErrors({"reason": "Gerekçe yaz."})
    return text


@transaction.atomic
def create_report(user, listing_id=None, message_id=None, reason="", note=""):
    """Tek hedefte aynı kişiden açık rapor çoğaltılmaz."""
    if not user.is_authenticated or not user.is_verified_member:
        raise Forbidden("Önce e-posta adresini doğrulamalısın.", code="unverified")
    if (listing_id is None) == (message_id is None):
        raise BadRequest("listing_id ya da message_id alanlarından yalnız biri gerekli.", code="bad_target")
    if reason not in dict(REASONS):
        raise FieldErrors({"reason": "Bir neden seç."})
    note = clean_block(note or "")
    if len(note) > 500:
        raise FieldErrors({"note": "Not en çok 500 karakter olabilir."})
    target = {}
    if listing_id is not None:
        listing = Listing.objects.filter(pk=listing_id, **rules.public_filter()).first()
        if listing is None:
            raise NotFound()
        if listing.owner_id == user.pk:
            raise FieldErrors({"reason": "Kendi ilanını şikâyet edemezsin."})
        target["listing"] = listing
    else:
        message = Message.objects.select_related("thread").filter(pk=message_id).first()
        if message is None or user.pk not in (message.thread.owner_id, message.thread.initiator_id):
            raise NotFound()
        if message.author_id == user.pk:
            raise FieldErrors({"reason": "Kendi mesajını şikâyet edemezsin."})
        target["message"] = message
    existing = Report.objects.filter(reporter=user, status="open", **target).first()
    if existing is not None:
        return existing, False
    ratelimit.hit("report", f"user:{user.pk}", "Bugün şikâyet sınırına ulaştın. Yarın tekrar dene.")
    try:
        with transaction.atomic():
            report = Report.objects.create(reporter=user, reason=reason, note=note, **target)
    except IntegrityError:
        return Report.objects.get(reporter=user, status="open", **target), False
    audit(user, "report.create", "report", report.pk, new="open")
    return report, True


def report_target_owner_id(report):
    return report.listing.owner_id if report.listing_id else report.message.author_id


@transaction.atomic
def decide_report(actor, report_id, decision, reason, hide_listing=False):
    """Karar gerekçelidir. Bildirene sonuç, işlem görene itiraz yolu bildirilir."""
    _staff(actor)
    if decision not in ("resolved", "dismissed"):
        raise BadRequest("Karar resolved ya da dismissed olmalı.", code="bad_decision")
    reason = _reason(reason)
    report = Report.objects.select_for_update(of=("self",)).select_related("listing", "message", "reporter").filter(pk=report_id).first()
    if report is None:
        raise NotFound()
    if report.status != "open":
        raise Conflict("Bu şikâyet zaten sonuçlandı.", code="already_decided")
    owner_id = report_target_owner_id(report)
    if actor.pk in (owner_id, report.reporter_id):
        raise Forbidden("Tarafı olduğun şikâyeti inceleyemezsin.", code="own_report")
    report.status, report.reviewer, report.decision = decision, actor, reason
    report.save()
    audit(actor, f"report.{decision}", "report", report.pk, "open", decision, reason)
    notify(report.reporter, "report_result", report.pk, f"report-result:{report.pk}")
    if decision == "resolved":
        if hide_listing and report.listing_id and report.listing.status in ("active", "pending"):
            listing_services.moderate(actor, report.listing_id, report.listing.version, "hide", reason)
        else:
            owner = User.objects.filter(pk=owner_id).first()
            if owner is not None:
                notify(owner, "report_action", report.pk, f"report-action:{report.pk}")
    return report


@transaction.atomic
def set_user_status(actor, user_id, action, reason):
    """Askıya alma ve geri açma yalnız yöneticiye açıktır."""
    _staff(actor, admin=True)
    if action not in ("suspend", "restore"):
        raise BadRequest("İşlem suspend ya da restore olmalı.", code="bad_action")
    reason = _reason(reason)
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        raise NotFound()
    if user.pk == actor.pk:
        raise Forbidden("Kendi hesabında bu işlemi yapamazsın.", code="own_account")
    expected, new = ("active", "suspended") if action == "suspend" else ("suspended", "active")
    if user.status != expected:
        raise Conflict("Hesap bu işleme uygun durumda değil.", code="invalid_transition")
    if action == "suspend":
        listing_services.hide_all(user, actor, "Hesap askıya alındı: " + reason)
    user.status = new
    user.save(update_fields=["status", "updated_at"])
    audit(actor, f"user.{action}", "user", user.pk, expected, new, reason)
    return user


def hide_audit(listing):
    return Audit.objects.filter(target_type="listing", target_id=listing.pk, action="listing.hide").order_by("-created_at").first()


@transaction.atomic
def create_appeal(user, listing_id, note):
    listing = Listing.objects.filter(pk=listing_id, owner=user, status=HIDDEN).first()
    if listing is None:
        raise NotFound()
    note = clean_block(note or "")
    if len(note) < 20:
        raise FieldErrors({"note": "İtirazını en az 20 karakterle açıkla."})
    if len(note) > 1000:
        raise FieldErrors({"note": "İtiraz en çok 1000 karakter olabilir."})
    if Appeal.objects.filter(listing=listing, status="open").exists():
        raise Conflict("Bu ilan için açık bir itirazın var.", code="appeal_open")
    last = hide_audit(listing)
    appeal = Appeal.objects.create(user=user, listing=listing, note=note, original_actor_id=last.actor_id if last else None)
    audit(user, "appeal.create", "appeal", appeal.pk, new="open")
    return appeal


@transaction.atomic
def decide_appeal(actor, appeal_id, decision, reason):
    """İtirazı, kararı veren kişiden farklı bir yetkili inceler."""
    _staff(actor)
    if decision not in ("upheld", "overturned"):
        raise BadRequest("Karar upheld ya da overturned olmalı.", code="bad_decision")
    reason = _reason(reason)
    appeal = Appeal.objects.select_for_update(of=("self",)).select_related("listing", "user").filter(pk=appeal_id).first()
    if appeal is None:
        raise NotFound()
    if appeal.status != "open":
        raise Conflict("Bu itiraz zaten sonuçlandı.", code="already_decided")
    if actor.pk in (appeal.original_actor_id, appeal.user_id):
        raise Forbidden("İtirazı, kararı veren kişiden farklı bir yetkili incelemeli.", code="same_reviewer")
    appeal.status, appeal.reviewer, appeal.decision = decision, actor, reason
    appeal.save()
    audit(actor, f"appeal.{decision}", "appeal", appeal.pk, "open", decision, reason)
    if decision == "overturned" and appeal.listing.status == HIDDEN:
        listing_services.moderate(actor, appeal.listing_id, appeal.listing.version, "review", reason)
    notify(appeal.user, "appeal_result", appeal.listing_id, f"appeal-result:{appeal.pk}")
    return appeal
