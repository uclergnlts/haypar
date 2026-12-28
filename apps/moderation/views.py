from django.contrib import messages as flash
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_otp import login as otp_login
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.models import User
from apps.core.auth import login_required, member_required, staff_required
from apps.core.errors import AppError, Conflict, FieldErrors, Forbidden, NotFound
from apps.core.http import get_bool, get_int, get_uuid, json_ok, payload, safe_next, see_other, wants_json
from apps.core.text import FLAG_LABELS
from apps.insights import selectors as insights
from apps.insights.models import Job
from apps.insights.services import operational_warnings
from apps.listings import rules
from apps.listings import services as listing_services
from apps.listings.models import HIDDEN, Listing
from apps.listings.selectors import price_view
from apps.listings.views import _attr_rows, _sale_mode_text

from . import selectors, services
from .models import REASONS, Appeal, Report

TABS = [("bekleyen", "Bekleyenler"), ("fiyat", "Fiyat uyarıları"), ("gizli", "Gizlenenler"), ("sikayet", "Şikâyetler"), ("itiraz", "İtirazlar"), ("gecmis", "İşlem geçmişi")]
ADMIN_TABS = [("uyeler", "Üyeler"), ("olcum", "Ölçüm"), ("isler", "Sistem")]


# --- ikinci faktör ---------------------------------------------------------


@require_http_methods(["GET", "POST"])
@login_required
def two_factor(request):
    """Yönetim erişimi için TOTP kurulumu ve doğrulaması."""
    user = request.user
    if not user.is_verified_member or user.role not in ("mod", "admin"):
        raise Forbidden()
    next_path = safe_next(request, "/yonetim/")
    device = TOTPDevice.objects.filter(user=user, confirmed=True).first()
    setup = device is None
    if setup:
        device = TOTPDevice.objects.filter(user=user, confirmed=False).first() or TOTPDevice.objects.create(user=user, name="Yönetim", confirmed=False)
    error = None
    if request.method == "POST":
        token = (payload(request).get("token") or "").replace(" ", "")
        allowed, _ = device.verify_is_allowed()
        if allowed and token.isdigit() and device.verify_token(token):
            if setup:
                device.confirmed = True
                device.save()
            otp_login(request, device)
            if wants_json(request):
                return json_ok({"verified": True})
            return see_other(next_path)
        error = "Kod hatalı ya da süresi geçti. Çok deneme yaptıysan biraz bekle."
        if wants_json(request):
            raise FieldErrors({"token": error})
    import base64

    context = {
        "setup": setup,
        "secret": base64.b32encode(device.bin_key).decode() if setup else "",
        "otpauth": device.config_url if setup else "",
        "error": error,
        "next": next_path,
    }
    return render(request, "moderation/two_factor.html", context, status=422 if error else 200)


# --- yönetim paneli --------------------------------------------------------


@require_GET
@staff_required()
def dashboard(request):
    tab = request.GET.get("sekme", "bekleyen")
    is_admin = request.user.role == "admin"
    tabs = TABS + (ADMIN_TABS if is_admin else [])
    if tab not in dict(tabs):
        raise Forbidden() if tab in dict(ADMIN_TABS) else NotFound()
    context = {"tab": tab, "tabs": tabs, "flag_labels": FLAG_LABELS}
    if tab in ("bekleyen", "fiyat"):
        context["items"] = selectors.pending(price_only=tab == "fiyat")
    elif tab == "gizli":
        context["items"] = selectors.hidden()
    elif tab == "sikayet":
        context["reports"] = selectors.open_reports()
    elif tab == "itiraz":
        context["appeals"] = selectors.open_appeals()
    elif tab == "gecmis":
        context["history"] = selectors.history()
    elif tab == "uyeler":
        q = (request.GET.get("q") or "").strip().lower()
        users = User.objects.order_by("-created_at")
        if q:
            users = users.filter(email__icontains=q) | users.filter(display_name__icontains=q)
        context.update({"users": users[:50], "q": q})
    elif tab == "olcum":
        context["metrics"] = insights.pilot_metrics()
    elif tab == "isler":
        context.update({"warnings": operational_warnings(), "failed_jobs": Job.objects.filter(state="failed").order_by("-updated_at")[:50], "queued": Job.objects.filter(state__in=["queued", "running"]).count()})
    return render(request, "moderation/dashboard.html", context)


@require_GET
@staff_required()
def dashboard_alias(request, tab):
    return see_other(f"/yonetim/?sekme={tab}")


@require_http_methods(["GET", "POST"])
@staff_required()
def review(request, listing_id):
    """İlanın medya ve alanları birlikte incelenir."""
    listing, media = selectors.review_item(listing_id)
    if listing is None:
        raise NotFound()
    error = None
    status = 200
    if request.method == "POST":
        data = payload(request)
        try:
            listing = listing_services.moderate(request.user, listing_id, get_int(data, "version"), data.get("action", ""), data.get("reason", ""), data.get("field", ""))
        except AppError as exc:
            if wants_json(request):
                raise
            error = exc.fields.get("reason", [exc.message])[0]
            status = exc.status
            listing, media = selectors.review_item(listing_id)
        else:
            if wants_json(request):
                return json_ok({"id": str(listing.pk), "version": listing.version, "status": listing.status})
            flash.success(request, f"İşlem kaydedildi: {listing.status_label}.")
            return see_other("/yonetim/")
    context = {
        "listing": listing,
        "media": media,
        "rows": _attr_rows(listing),
        "sale_mode": _sale_mode_text(listing),
        "price": price_view(listing),
        "flags": sorted(set(rules.text_flags(listing)) | set(rules.price_flags(listing))),
        "flag_labels": FLAG_LABELS,
        "problems": rules.full_errors(listing, media),
        "reject_fields": rules.REJECT_FIELDS,
        "own": listing.owner_id == request.user.pk,
        "error": error,
        "hide_reason": services.hide_audit(listing) if listing.status == HIDDEN else None,
    }
    return render(request, "moderation/review.html", context, status=status)


@require_POST
@staff_required()
def report_decide(request, report_id):
    data = payload(request)
    try:
        report = services.decide_report(request.user, report_id, data.get("decision", ""), data.get("reason", ""), get_bool(data, "hide_listing", False))
    except (FieldErrors, Conflict, Forbidden) as exc:
        if wants_json(request):
            raise
        flash.error(request, exc.fields.get("reason", [exc.message])[0])
        return see_other("/yonetim/?sekme=sikayet")
    if wants_json(request):
        return json_ok({"id": str(report.pk), "status": report.status})
    flash.success(request, "Şikâyet sonuçlandırıldı.")
    return see_other("/yonetim/?sekme=sikayet")


@require_POST
@staff_required()
def appeal_decide(request, appeal_id):
    data = payload(request)
    try:
        appeal = services.decide_appeal(request.user, appeal_id, data.get("decision", ""), data.get("reason", ""))
    except (FieldErrors, Conflict, Forbidden) as exc:
        if wants_json(request):
            raise
        flash.error(request, exc.fields.get("reason", [exc.message])[0])
        return see_other("/yonetim/?sekme=itiraz")
    if wants_json(request):
        return json_ok({"id": str(appeal.pk), "status": appeal.status})
    flash.success(request, "İtiraz sonuçlandırıldı.")
    return see_other("/yonetim/?sekme=itiraz")


@require_POST
@staff_required(admin_only=True)
def user_status(request, user_id):
    data = payload(request)
    try:
        user = services.set_user_status(request.user, user_id, data.get("action", ""), data.get("reason", ""))
    except (FieldErrors, Conflict, Forbidden) as exc:
        if wants_json(request):
            raise
        flash.error(request, exc.fields.get("reason", [exc.message])[0])
        return see_other("/yonetim/?sekme=uyeler")
    if wants_json(request):
        return json_ok({"id": str(user.pk), "status": user.status})
    flash.success(request, "Hesap durumu güncellendi.")
    return see_other("/yonetim/?sekme=uyeler")


# --- üye tarafı --------------------------------------------------------------


@require_http_methods(["GET", "POST"])
@member_required
def report(request):
    """Şikâyet formu. Hedef ilan ya da kullanıcının katıldığı konuşmadaki bir mesajdır."""
    data = payload(request) if request.method == "POST" else request.GET
    listing_id = get_uuid(data, "listing_id", required=False)
    message_id = get_uuid(data, "message_id", required=False)
    context = {"listing_id": listing_id or "", "message_id": message_id or "", "reasons": REASONS, "next": safe_next(request, "/")}
    if request.method == "GET":
        if (listing_id is None) == (message_id is None):
            raise NotFound()
        return render(request, "moderation/report.html", context)
    try:
        item, created = services.create_report(request.user, listing_id, message_id, data.get("reason", ""), data.get("note", ""))
    except FieldErrors as exc:
        if wants_json(request):
            raise
        return render(request, "moderation/report.html", {**context, "errors": exc.fields, "reason": data.get("reason", ""), "note": data.get("note", "")}, status=422)
    if wants_json(request):
        return json_ok({"id": str(item.pk), "status": item.status}, status=201 if created else 200)
    flash.success(request, "Şikâyetin alındı. Sonucu bildirimlerinden görebilirsin." if created else "Bu içerik için açık bir şikâyetin zaten var.")
    return see_other(context["next"])


@require_GET
@member_required
def report_outcome(request, report_id):
    """Bildiren kişi sonucu, işlem gören kişi kararı görür."""
    item = Report.objects.select_related("listing", "message").filter(pk=report_id).first()
    if item is None:
        raise NotFound()
    user = request.user
    is_reporter = item.reporter_id == user.pk
    is_target = services.report_target_owner_id(item) == user.pk and item.status == "resolved"
    if not (is_reporter or is_target):
        raise NotFound()
    return render(request, "moderation/outcome.html", {"item": item, "is_reporter": is_reporter, "reason_label": dict(REASONS)[item.reason]})


@require_http_methods(["GET", "POST"])
@member_required
def appeal(request, listing_id):
    """Gizlenen ilan için itiraz. Kararı veren dışındaki bir yetkili inceler."""
    listing = Listing.objects.filter(pk=listing_id, owner=request.user).exclude(status="deleted").first()
    if listing is None:
        raise NotFound()
    appeals = list(Appeal.objects.filter(listing=listing).order_by("-created_at")[:5])
    context = {"listing": listing, "appeals": appeals, "hide": services.hide_audit(listing), "can_appeal": listing.status == HIDDEN and not any(a.status == "open" for a in appeals)}
    if request.method == "GET":
        return render(request, "moderation/appeal.html", context)
    data = payload(request)
    try:
        item = services.create_appeal(request.user, listing_id, data.get("note", ""))
    except FieldErrors as exc:
        if wants_json(request):
            raise
        return render(request, "moderation/appeal.html", {**context, "errors": exc.fields, "note": data.get("note", "")}, status=422)
    if wants_json(request):
        return json_ok({"id": str(item.pk)}, status=201)
    flash.success(request, "İtirazın alındı. Farklı bir yetkili inceleyecek.")
    return see_other(f"/itiraz/{listing_id}/")
