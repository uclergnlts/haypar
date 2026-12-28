import uuid

from django.contrib import messages as flash
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.auth import member_required
from apps.core.errors import Conflict, FieldErrors, NotFound
from apps.core.http import get_bool, get_uuid, json_ok, payload, safe_next, see_other, wants_json
from apps.listings import selectors as listing_selectors
from apps.listings.models import DELETED, Listing

from . import selectors, services
from .models import Notification


@require_POST
@member_required
def start(request, listing_id):
    """POST /islem/<id>/mesaj/ : konuşmayı bul ya da oluştur, ilk mesajla birlikte kaydet."""
    data = payload(request)
    try:
        thread, message, created = services.start(
            request.user, listing_id, data.get("body"), data.get("client_uuid"), get_uuid(data, "offer_listing_id", required=False)
        )
    except Conflict as exc:
        if wants_json(request) or not getattr(exc, "thread_id", None):
            raise
        flash.info(request, exc.message)
        return see_other(f"/mesajlar/{exc.thread_id}/")
    except FieldErrors as exc:
        if wants_json(request):
            raise
        listing = Listing.objects.select_related("species", "owner", "district__province").filter(pk=listing_id).first()
        if listing is None:
            raise NotFound() from exc
        context = {
            "listing": listing,
            "errors": exc.fields,
            "body": data.get("body", ""),
            "client_uuid": data.get("client_uuid") or uuid.uuid4(),
            "offers": listing_selectors.eligible_offers(request.user, listing) if listing.kind == "want" else [],
            "offer_listing_id": data.get("offer_listing_id", ""),
        }
        return render(request, "messaging/compose.html", context, status=422)
    if wants_json(request):
        return json_ok({"thread_id": str(thread.pk), "message": selectors.message_json(message, request.user)}, status=201 if created else 200)
    return see_other(f"/mesajlar/{thread.pk}/")


@require_GET
@member_required
def inbox(request):
    threads = selectors.threads_for(request.user)
    if wants_json(request):
        data = [
            {"id": str(t.pk), "listing_id": str(t.listing_id), "partner": t.partner.public_name, "unread": t.unread, "last_at": t.last_at.isoformat()}
            for t in threads
        ]
        return json_ok(data, {"total": len(data)})
    return render(request, "messaging/inbox.html", {"threads": threads, "active": None})


@require_http_methods(["GET", "POST"])
@member_required
def thread(request, thread_id):
    user = request.user
    if request.method == "POST":
        data = payload(request)
        try:
            message, created = services.post(user, thread_id, data.get("body"), data.get("client_uuid"))
        except (FieldErrors, Conflict) as exc:
            if wants_json(request):
                raise
            return _thread_page(request, thread_id, error=exc.fields.get("body", [exc.message])[0], body=data.get("body", ""), status=exc.status)
        if wants_json(request):
            return json_ok(selectors.message_json(message, user), status=201 if created else 200)
        return see_other(f"/mesajlar/{thread_id}/")
    if wants_json(request):
        item = selectors.get_thread(user, thread_id)
        rows = selectors.messages(item, get_uuid(request.GET, "after_id", required=False), get_uuid(request.GET, "before_id", required=False))
        reason = selectors.readonly_reason(item)
        return json_ok([selectors.message_json(m, user) for m in rows], {"count": len(rows), "readonly": bool(reason), "readonly_reason": reason or ""})
    return _thread_page(request, thread_id)


def _thread_page(request, thread_id, error=None, body="", status=200):
    user = request.user
    item = selectors.get_thread(user, thread_id)
    rows = selectors.messages(item)
    if rows and request.method == "GET":
        services.mark_read(user, thread_id, rows[-1].pk)
    context = {
        "threads": selectors.threads_for(user),
        "active": item,
        "rows": rows,
        "has_more": len(rows) == 50,
        "readonly_reason": selectors.readonly_reason(item),
        "blocked_by_me": item.partner.pk in set(user.blocks_made.values_list("blocked_id", flat=True)),
        "client_uuid": uuid.uuid4(),
        "error": error,
        "body": body,
    }
    return render(request, "messaging/inbox.html", context, status=status)


@require_POST
@member_required
def read(request, thread_id):
    count = services.mark_read(request.user, thread_id, get_uuid(payload(request), "through_id"))
    if wants_json(request):
        return json_ok({"read": count})
    return see_other(f"/mesajlar/{thread_id}/")


@require_POST
@member_required
def block(request, user_id):
    enabled = services.set_block(request.user, user_id, get_bool(payload(request), "enabled"))
    if wants_json(request):
        return json_ok({"enabled": enabled})
    flash.success(request, "Kullanıcı engellendi. Yeni mesaj alıp gönderemezsiniz." if enabled else "Engel kaldırıldı.")
    return see_other(safe_next(request, "/hesabim/"))


@require_GET
@member_required
def notifications(request):
    rows = selectors.notifications(request.user)
    if wants_json(request):
        data = [{"id": str(n.pk), "type": n.type, "text": n.text, "read": n.read_at is not None, "created_at": n.created_at.isoformat()} for n in rows]
        return json_ok(data, {"total": len(data)})
    return render(request, "messaging/notifications.html", {"rows": rows})


@require_POST
@member_required
def notifications_read(request):
    data = payload(request)
    everything = str(data.get("all", "")).lower() in ("1", "true", "on")
    count = services.mark_notifications(request.user, get_uuid(data, "id", required=not everything), everything)
    if wants_json(request):
        return json_ok({"read": count})
    return see_other("/bildirimler/")


@require_GET
@member_required
def notification_open(request, notification_id):
    """Bildirimi okundu yapar ve ilgili sayfaya götürür."""
    row = Notification.objects.filter(pk=notification_id, user=request.user).first()
    if row is None:
        raise NotFound()
    services.mark_notifications(request.user, row.pk)
    if row.type in ("message", "offer"):
        return redirect(f"/mesajlar/{row.object_id}/")
    if row.type in ("report_result", "report_action"):
        return redirect(f"/sikayet/{row.object_id}/")
    if row.type == "system":
        return redirect("/yonetim/isler/")
    listing = Listing.objects.filter(pk=row.object_id).exclude(status=DELETED).first()
    if listing is None:
        return redirect("/bildirimler/")
    if row.type in ("hidden", "appeal_result"):
        return redirect(f"/itiraz/{listing.pk}/")
    if row.type == "rejected":
        return redirect(listing.edit_url)
    return redirect(listing.get_absolute_url())
