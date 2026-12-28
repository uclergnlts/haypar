import mimetypes
import re
import uuid

from django.contrib import messages as flash
from django.http import FileResponse, HttpResponse, HttpResponsePermanentRedirect
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import User
from apps.catalog import selectors as catalog
from apps.core.auth import member_required
from apps.core.errors import BadRequest, Conflict, FieldErrors, NotFound
from apps.core.forms import apply_errors
from apps.core.http import get_bool, get_int, get_uuid, json_ok, payload, safe_next, see_other, wants_json
from apps.core.money import MoneyError, input_value, parse_tl, words_tl
from apps.core.text import locative
from apps.insights.services import record_event
from apps.messaging import selectors as messaging

from . import media as store
from . import rules, selectors, services
from .forms import AGE_FACTOR, PREGNANCY_LABELS, AnimalForm, PriceForm, StoryForm, split_age
from .models import ACTIVE, DRAFT, PENDING, PURPOSES, RADII, REJECTED, SALE, SEXES, WANT, Listing, Media

STEP_TITLES = {1: "Hayvan", 2: "Fiyat ve yer", 3: "Anlatım", 4: "Kontrol"}
ACTION_TEXT = {
    "sold": ("Satıldı olarak işaretle", "ilanını satıldı olarak işaretlemek istiyor musun? İlan listeden kalkar, konuşmalar salt okunur olur."),
    "fulfilled": ("Talep karşılandı", "talebini karşılandı olarak işaretlemek istiyor musun? Talep listeden kalkar."),
    "withdraw": ("Yayından geri çek", "ilanını geri çekmek istiyor musun? İstersen sonra yeniden incelemeye gönderebilirsin."),
    "delete": ("Sil", "ilanını silmek istiyor musun? Bu işlem geri alınamaz."),
}


# --- keşif ---------------------------------------------------------------


@require_GET
def home(request):
    tab = WANT if request.GET.get("sekme") == "talep" else SALE
    latest = selectors.decorate(
        selectors.public(SALE).select_related(*selectors.RELATED).prefetch_related(selectors.READY_MEDIA).order_by("-published_at", "id")[:8],
        request.user,
    )
    context = {"tab": tab, "latest": latest, "species": catalog.species_list(), "provinces": catalog.provinces(), "compare_ids": _compare_ids(request)}
    return render(request, "listings/home.html", context)


def _convenience_redirect(request, path):
    """Formdaki TL ve ay/yıl girişlerini kuruş ve gün parametrelerine çevirir."""
    get = request.GET
    extra = ("min_tl", "max_tl", "min_age", "max_age", "age_unit")
    if not any(key in get for key in extra):
        return None
    params = get.copy()
    for src, dst in (("min_tl", "min_price"), ("max_tl", "max_price")):
        raw = (params.pop(src, [""])[0] or "").strip()
        params.pop(dst, None)
        if raw:
            try:
                params[dst] = str(parse_tl(raw))
            except MoneyError:
                flash.warning(request, "Fiyat filtresi anlaşılamadı, uygulanmadı. 25.000 ya da 25000 biçiminde yaz.")
    factor = AGE_FACTOR.get((params.pop("age_unit", ["month"])[0] or "month"), 30)
    for src, dst in (("min_age", "min_days"), ("max_age", "max_days")):
        raw = (params.pop(src, [""])[0] or "").strip()
        params.pop(dst, None)
        if raw.isdigit():
            params[dst] = str(int(raw) * factor)
    params.pop("page", None)
    for key in [k for k in params if not params.get(k)]:
        params.pop(key)
    return redirect(path + ("?" + params.urlencode() if params else ""))


def _search(request, kind):
    path = "/ilanlar/" if kind == SALE else "/talepler/"
    redirected = _convenience_redirect(request, path)
    if redirected is not None and not wants_json(request):
        return redirected
    query = selectors.SearchQuery(request.GET, kind)
    if wants_json(request):
        if query.errors:
            raise BadRequest("Arama parametreleri hatalı.", code="bad_query", fields={k: [v] for k, v in query.errors.items()})
        items, meta = selectors.search(query, request.user)
        return json_ok([selectors.to_json(item) for item in items], meta)
    items, meta = selectors.search(query, request.user)
    active = query.active()
    if any(request.GET.get(key) for key, _ in active) or request.GET.get("page") or request.GET.get("sort"):
        request.noindex = True  # filtre sayfaları dizine girmez
    if meta["total"] == 0 and active:
        record_event("search_empty", demo=False)
    chips = [{"label": label, "url": path + "?" + query.params(drop=[key])} for key, label in active]
    origin = query.origin()
    min_age = max_age = ""
    age_unit = "month"
    if query.min_days is not None or query.max_days is not None:
        low, high, age_unit = split_age(query.min_days or 0, query.max_days or 0)
        min_age = low if query.min_days is not None else ""
        max_age = high if query.max_days is not None else ""
    context = {
        "kind": kind,
        "path": path,
        "query": query,
        "items": items,
        "meta": meta,
        "chips": chips,
        "last_chip": chips[-1] if chips else None,
        "clear_url": path,
        "sorts": [(k, v) for k, v in selectors.SORTS if k != "distance" or origin is not None],
        "species": catalog.species_list(),
        "breeds": catalog.breeds_of(query.species) if query.species else [],
        "provinces": catalog.provinces(),
        "districts": catalog.districts_of(query.province) if query.province else [],
        "purposes": PURPOSES,
        "sexes": [s for s in SEXES if s[0] != "any" or kind == WANT],
        "radii": RADII,
        "min_tl": input_value(query.min_price),
        "max_tl": input_value(query.max_price),
        "min_age": min_age,
        "max_age": max_age,
        "age_unit": age_unit,
        "base_qs": query.params(),
        "page_prev": query.params(page=meta["page"] - 1) if meta["page"] > 1 else None,
        "page_next": query.params(page=meta["page"] + 1) if meta["page"] < meta["pages"] else None,
        "compare_ids": _compare_ids(request),
    }
    return render(request, "listings/search.html", context)


@require_GET
def sale_list(request):
    return _search(request, SALE)


@require_GET
def want_list(request):
    return _search(request, WANT)


def _compare_ids(request):
    return {str(i) for i in request.session.get(services.COMPARE_KEY, [])}


def _attr_rows(listing):
    rows = [
        ("Tür", listing.species.title),
        ("Irk", listing.breed.title if listing.breed_id else ("Tüm ırklar" if listing.kind == WANT else "Belirtilmedi")),
        ("Amaç", listing.get_purpose_display()),
        ("Cinsiyet", listing.get_sex_display()),
        ("Adet", f"{listing.qty} {listing.unit_label}"),
        ("Yaş", selectors.age_text(listing.age_min_days, listing.age_max_days) + " (yaklaşık)"),
    ]
    attrs = listing.attrs or {}
    if "live_weight_kg" in attrs:
        rows.append(("Canlı ağırlık", f"{attrs['live_weight_kg']} kg (satıcı beyanı)"))
    if "pregnancy" in attrs:
        rows.append(("Gebelik", PREGNANCY_LABELS.get(attrs["pregnancy"], "Belirtilmedi")))
    if "milk_l_day" in attrs:
        rows.append(("Günlük süt", f"{str(attrs['milk_l_day']).replace('.', ',')} litre (satıcı beyanı)"))
    if "eggs_week" in attrs:
        rows.append(("Haftalık yumurta", f"{attrs['eggs_week']} adet (satıcı beyanı)"))
    return rows


def _sale_mode_text(listing):
    if listing.kind == WANT:
        return ""
    if listing.qty == 1:
        return "Tek hayvan"
    return "Tek tek satılır" if listing.split else "Yalnız toplu satılır, sürü bölünmez"


def _detail(request, listing_id, slug, kind):
    listing, mode = selectors.get_public_view(listing_id, kind, request.user)
    if slug != (listing.slug or "ilan"):
        return HttpResponsePermanentRedirect(listing.get_absolute_url())
    user = request.user
    selectors.decorate([listing], user)
    is_owner = user.is_authenticated and listing.owner_id == user.pk
    related = selectors.decorate(selectors.similar(listing), user)
    context = {
        "listing": listing,
        "mode": mode,
        "is_owner": is_owner,
        "similar": related,
        "compare_ids": _compare_ids(request),
    }
    if mode == "closed":
        request.noindex = True
        return render(request, "listings/closed.html", context, status=410)
    if not listing.is_public:
        request.noindex = True
    else:
        request.canonical = listing.get_absolute_url()
    thread = None
    offers = []
    if user.is_authenticated and not is_owner:
        thread = messaging.find_thread(user, listing)
        if kind == WANT and thread is None and user.is_verified_member:
            offers = selectors.eligible_offers(user, listing)
    ready = listing.ready_media
    context.update(
        {
            "images": [m for m in ready if m.kind == "image"],
            "video": next((m for m in ready if m.kind == "video"), None),
            "rows": _attr_rows(listing),
            "sale_mode": _sale_mode_text(listing),
            "thread": thread,
            "offers": offers,
            "matches": selectors.matches_for(listing) if (is_owner and kind == WANT) else [],
            "client_uuid": uuid.uuid4(),
            "canonical": getattr(request, "canonical", None),
            "blocked": user.is_authenticated and not is_owner and messaging.is_blocked(user.pk, listing.owner_id),
        }
    )
    if wants_json(request):
        return json_ok(selectors.to_json(listing))
    return render(request, "listings/detail.html", context)


@require_GET
def sale_detail(request, listing_id, slug="ilan"):
    return _detail(request, listing_id, slug, SALE)


@require_GET
def want_detail(request, listing_id, slug="ilan"):
    return _detail(request, listing_id, slug, WANT)


@require_GET
def producer(request, user_id):
    """Yalnız görünen ad, tanıtım, üyelik ayı ve aktif ilanlar."""
    owner = User.objects.filter(pk=user_id, status="active").first()
    if owner is None:
        raise NotFound()
    request.noindex = True
    items = selectors.decorate(
        selectors.public().filter(owner=owner).select_related(*selectors.RELATED).prefetch_related(selectors.READY_MEDIA).order_by("-published_at", "id")[:60],
        request.user,
    )
    return render(request, "listings/producer.html", {"owner": owner, "items": items, "compare_ids": _compare_ids(request)})


@require_GET
def compare(request):
    request.noindex = True
    items = selectors.compare_items(request.session)
    rows = []
    if items:
        rows = [
            ("Birim fiyat", [i.price["unit"] if i.price else "Belirtilmedi" for i in items]),
            ("Toplam", [i.price["total"] or "Belirtilmedi" if i.price else "Belirtilmedi" for i in items]),
            ("Adet", [f"{i.qty} {i.unit_label}" for i in items]),
            ("Yaş", [selectors.age_text(i.age_min_days, i.age_max_days) for i in items]),
            ("Amaç", [i.get_purpose_display() for i in items]),
            ("Irk", [i.breed.title if i.breed_id else "Belirtilmedi" for i in items]),
            ("Konum", [f"{i.district.name}, {i.district.province.name}" if i.district_id else "Belirtilmedi" for i in items]),
            ("Satış şekli", [_sale_mode_text(i) or "Belirtilmedi" for i in items]),
        ]
    return render(request, "listings/compare.html", {"items": items, "rows": rows})


@require_POST
def compare_set(request):
    data = payload(request)
    listing_id = get_uuid(data, "listing_id")
    back = safe_next(request, "/kiyasla/")
    try:
        ids = services.set_compare(request.session, listing_id, get_bool(data, "enabled"))
    except FieldErrors as exc:
        if wants_json(request):
            raise
        flash.error(request, exc.fields["listing_id"][0])
        return see_other(back)
    if wants_json(request):
        return json_ok({"ids": ids})
    return see_other(back)


@require_POST
@member_required
def favorite(request, listing_id):
    enabled = services.set_favorite(request.user, listing_id, get_bool(payload(request), "enabled"))
    if wants_json(request):
        return json_ok({"enabled": enabled})
    return see_other(safe_next(request, "/favoriler/"))


@require_GET
@member_required
def favorites(request):
    return render(request, "listings/favorites.html", {"items": selectors.favorites(request.user), "compare_ids": _compare_ids(request)})


# --- medya ----------------------------------------------------------------

_RANGE = re.compile(r"bytes=(\d*)-(\d*)$")


@require_GET
def media_file(request, media_id, variant):
    media = Media.objects.select_related("listing__owner", "listing__species").filter(pk=media_id).first()
    if media is None or not selectors.media_access(media, request.user):
        raise NotFound()
    path = store.variant_path(media, variant)
    if path is None or not path.exists():
        raise NotFound()
    size = path.stat().st_size
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    match = _RANGE.match(request.headers.get("Range", ""))
    if match and (match.group(1) or match.group(2)):
        start = int(match.group(1)) if match.group(1) else max(0, size - int(match.group(2)))
        end = min(int(match.group(2)), size - 1) if match.group(1) and match.group(2) else size - 1
        if start > end or start >= size:
            response = HttpResponse(status=416)
            response["Content-Range"] = f"bytes */{size}"
            return response
        with open(path, "rb") as handle:
            handle.seek(start)
            response = HttpResponse(handle.read(end - start + 1), status=206, content_type=content_type)
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
    else:
        response = FileResponse(open(path, "rb"), content_type=content_type)  # noqa: SIM115
        response["Content-Length"] = str(size)
    response["Accept-Ranges"] = "bytes"
    response["Cache-Control"] = "private, max-age=120"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _media_json(media):
    return {
        "id": str(media.pk),
        "kind": media.kind,
        "state": media.state,
        "position": media.position,
        "error": store.ERROR_TEXT.get(media.error_code, "") if media.state == "failed" else "",
        "thumb_url": media.thumb_url if media.state == "ready" else "",
    }


@require_http_methods(["GET", "POST"])
@member_required
def media_upload(request, listing_id):
    """POST dosya yükler (202), GET sahibi için durum listesini verir."""
    user = request.user
    if request.method == "GET":
        listing = selectors.get_owned(listing_id, user)
        rows = Media.objects.filter(listing=listing).order_by("position")
        return json_ok([_media_json(m) for m in rows], {"version": listing.version})
    version = get_int(request.POST, "version")
    try:
        listing, media = services.add_media(user, listing_id, version, request.FILES.get("file"))
    except (FieldErrors, Conflict) as exc:
        if wants_json(request):
            raise
        flash.error(request, exc.fields.get("file", [exc.message])[0])
        return see_other(f"/hesabim/ilanlar/{listing_id}/duzenle/?adim=3#medya")
    if wants_json(request):
        return json_ok({"media_id": str(media.pk), "version": listing.version, "media": _media_json(media)}, status=202)
    return see_other(listing.edit_url + "?adim=3#medya")


@require_POST
@member_required
def media_edit(request, listing_id):
    data = payload(request)
    version = get_int(data, "version")
    remove_id = get_uuid(data, "remove_id", required=False)
    media_ids = None
    if remove_id is None:
        raw = data.getlist("media_ids") if hasattr(data, "getlist") else data.get("media_ids")
        if isinstance(raw, str):
            raw = [raw]
        if raw and len(raw) == 1 and "," in raw[0]:
            raw = raw[0].split(",")
        try:
            media_ids = [uuid.UUID(str(v).strip()) for v in (raw or [])]
        except ValueError as exc:
            raise BadRequest("media_ids geçerli kimlikler olmalı.", code="bad_media_ids") from exc
        move, direction = get_uuid(data, "move_id", required=False), data.get("direction")
        if move is not None and not media_ids:
            order = list(Media.objects.filter(listing_id=listing_id, listing__owner=request.user).order_by("position").values_list("pk", flat=True))
            if move not in order:
                raise NotFound("Bu dosya bu ilana ait değil.", code="media_not_found")
            index = order.index(move)
            swap = index - 1 if direction == "up" else index + 1
            if 0 <= swap < len(order):
                order[index], order[swap] = order[swap], order[index]
            media_ids = order
        if not media_ids:
            raise BadRequest("remove_id ya da media_ids gerekli.", code="missing_media_action")
    try:
        listing = services.edit_media(request.user, listing_id, version, remove_id, media_ids)
    except Conflict as exc:
        if wants_json(request):
            raise
        flash.error(request, exc.message)
        return see_other(f"/hesabim/ilanlar/{listing_id}/duzenle/?adim=3#medya")
    if wants_json(request):
        rows = Media.objects.filter(listing=listing).order_by("position")
        return json_ok([_media_json(m) for m in rows], {"version": listing.version})
    return see_other(listing.edit_url + "?adim=3#medya")


# --- satıcı -----------------------------------------------------------------


def _animal_context():
    return {"species_all": catalog.species_list(), "breeds_all": catalog.all_breeds()}


@require_http_methods(["GET", "POST"])
@member_required
def new_listing(request):
    """Satıyorum ya da Arıyorum seçimi ve ilk adım. Taslak ilk geçerli adımda oluşur."""
    data = payload(request) if request.method == "POST" else request.GET
    kind = data.get("kind") or request.GET.get("tur")
    if kind not in (SALE, WANT):
        if request.method == "POST":
            raise BadRequest("kind sale ya da want olmalı.", code="bad_kind")
        return render(request, "listings/new_choice.html")
    form = AnimalForm(data if request.method == "POST" else None, kind=kind)
    context = {"kind": kind, "step": 1, "steps": STEP_TITLES, "max_step": 1, "listing": None, **_animal_context()}
    if request.method == "POST" and form.is_valid():
        try:
            listing = services.create_draft(request.user, kind, form.cleaned_data)
        except FieldErrors as exc:
            if wants_json(request):
                raise
            apply_errors(form, exc)
        else:
            if wants_json(request):
                return json_ok({"id": str(listing.pk), "version": listing.version}, status=201)
            return see_other(listing.edit_url + "?adim=2")
    if request.method == "POST" and wants_json(request):
        raise FieldErrors(form.error_dict())
    return render(request, "listings/wizard.html", {**context, "form": form}, status=422 if request.method == "POST" else 200)


def _step_form(listing, step, data=None):
    if step == 1:
        low, high, unit = split_age(listing.age_min_days, listing.age_max_days)
        initial = {
            "species": listing.species.slug,
            "breed": listing.breed.slug if listing.breed_id else "",
            "purpose": listing.purpose,
            "sex": listing.sex,
            "qty": listing.qty,
            "age_min": low,
            "age_max": high if high != low else None,
            "age_unit": unit,
            **(listing.attrs or {}),
        }
        return AnimalForm(data, kind=listing.kind, initial=initial)
    if step == 2:
        initial = {
            "sale_mode": "single" if listing.split else "bulk",
            "price_mode": listing.price_mode,
            "amount": input_value(listing.amount_kurus),
            "province": listing.district.province.code if listing.district_id else "",
            "district": listing.district_id,
            "radius_km": listing.radius_km or "",
        }
        return PriceForm(data, listing=listing, initial=initial)
    return StoryForm(data, initial={"title": listing.title, "description": listing.description})


def _suggest_title(listing):
    place = locative(listing.district.name) + " " if listing.district_id else ""
    breed = listing.breed.title if listing.breed_id and listing.breed.slug not in ("diger", "melez") else listing.species.title
    purpose = listing.get_purpose_display().lower() if listing.purpose != "other" else ""
    words = [f"{listing.qty} {listing.unit_label}", purpose, breed]
    if listing.kind == WANT:
        words.append("arıyorum")
    return (place + " ".join(w for w in words if w))[:100]


def _render_step(request, listing, step, form=None, errors=None, conflict=None, status=200):
    context = {
        "listing": listing,
        "kind": listing.kind,
        "step": step,
        "steps": STEP_TITLES,
        "max_step": min(4, listing.completed_step + 1),
        "form": form,
        "conflict": conflict,
        "errors": errors or {},
        "live_warning": listing.status in (ACTIVE, PENDING),
        "reject_step": rules.STEP_OF_FIELD.get(listing.reject_field) if listing.reject_reason else None,
    }
    if step == 1:
        context.update(_animal_context())
    elif step == 2:
        context.update({"provinces": catalog.provinces_with_districts(), "districts_all": catalog.all_districts()})
    elif step == 3:
        context.update({"media": list(Media.objects.filter(listing=listing).order_by("position")), "suggestion": _suggest_title(listing), "media_errors": store.ERROR_TEXT})
    else:
        selectors.decorate([listing], None)
        media = list(Media.objects.filter(listing=listing).order_by("position"))
        problems = rules.full_errors(listing, media)
        context.update(
            {
                "rows": _attr_rows(listing),
                "sale_mode": _sale_mode_text(listing),
                "images": [m for m in media if m.kind == "image" and m.state == "ready"],
                "video": next((m for m in media if m.kind == "video" and m.state == "ready"), None),
                "problems": [(rules.STEP_OF_FIELD.get(field, 1), field, text) for field, text in problems.items()],
                "price_words": words_tl(listing.total_kurus) if listing.total_kurus else "",
                "unit_words": words_tl(listing.amount_kurus) if listing.amount_kurus and listing.price_mode == "unit" else "",
                "price_flags": rules.price_flags(listing) if not problems else [],
                "contact_flags": rules.text_flags(listing),
                "can_submit": listing.status in services.OWNER_ACTIONS["submit"][0],
            }
        )
    return render(request, "listings/wizard.html", context, status=status)


@require_http_methods(["GET", "POST"])
@member_required
def edit_listing(request, listing_id):
    user = request.user
    listing = selectors.get_owned(listing_id, user)
    if request.method == "GET":
        if listing.status not in services.EDITABLE:
            flash.info(request, "Bu ilan şu anki durumunda düzenlenemez.")
            return redirect("/hesabim/ilanlar/?sekme=kapanan")
        allowed = min(4, listing.completed_step + 1)
        raw = request.GET.get("adim", "")
        step = int(raw) if raw.isdigit() and 1 <= int(raw) <= 4 else allowed
        if step > allowed:  # yalnız tamamlanmış adımlara dönüş
            return redirect(f"{listing.edit_url}?adim={allowed}")
        return _render_step(request, listing, step, None if step == 4 else _step_form(listing, step))
    data = payload(request)
    step, version = get_int(data, "adim"), get_int(data, "version")
    if step not in (1, 2, 3):
        raise BadRequest("adim 1, 2 ya da 3 olmalı.", code="bad_step")
    form = _step_form(listing, step, data)
    if not form.is_valid():
        if wants_json(request):
            raise FieldErrors(form.error_dict())
        return _render_step(request, listing, step, form, status=422)
    try:
        listing = services.save_step(user, listing_id, step, version, form.cleaned_data)
    except FieldErrors as exc:
        if wants_json(request):
            raise
        return _render_step(request, listing, step, form, errors=exc.fields, status=422)
    except Conflict as exc:
        if wants_json(request):
            raise
        return _render_step(request, selectors.get_owned(listing_id, user), step, form, conflict=exc.message, status=409)
    if wants_json(request):
        return json_ok({"id": str(listing.pk), "version": listing.version, "status": listing.status, "completed_step": listing.completed_step})
    return see_other(f"{listing.edit_url}?adim={step + 1}")


@require_POST
@member_required
def change_status(request, listing_id):
    data = payload(request)
    action, version = data.get("action", ""), get_int(data, "version")
    flags = {"accepted_info": get_bool(data, "accepted_info", False), "accepted_rules": get_bool(data, "accepted_rules", False), "price_confirm": data.get("price_confirm", "")}
    try:
        listing = services.change_status(request.user, listing_id, version, action, flags)
    except FieldErrors as exc:
        if wants_json(request) or action != "submit":
            raise
        return _render_step(request, selectors.get_owned(listing_id, request.user), 4, errors=exc.fields, status=422)
    except Conflict as exc:
        if wants_json(request):
            raise
        flash.error(request, exc.message)
        return see_other("/hesabim/ilanlar/")
    if wants_json(request):
        return json_ok({"id": str(listing.pk), "version": listing.version, "status": listing.status})
    if action == "submit":
        return see_other(f"/hesabim/ilanlar/{listing.pk}/gonderildi/")
    done = {"sold": "İlan satıldı olarak işaretlendi.", "fulfilled": "Talep karşılandı olarak işaretlendi.", "withdraw": "İlan yayından geri çekildi.", "delete": "İlan silindi."}
    flash.success(request, done[action])
    return see_other("/hesabim/ilanlar/?sekme=" + ("taslak" if action == "delete" else "kapanan"))


@require_GET
@member_required
def submitted(request, listing_id):
    listing = selectors.get_owned(listing_id, request.user)
    return render(request, "listings/submitted.html", {"listing": listing})


@require_GET
@member_required
def confirm_action(request, listing_id):
    """Satıldı, talep karşılandı, geri çek ve sil işlemlerinde başlığı içeren onay."""
    listing = selectors.get_owned(listing_id, request.user)
    action = request.GET.get("islem", "")
    if action not in ACTION_TEXT:
        raise NotFound()
    label, question = ACTION_TEXT[action]
    return render(request, "listings/confirm.html", {"listing": listing, "action": action, "label": label, "question": question})


@require_GET
@member_required
def my_listings(request):
    tab = request.GET.get("sekme", "yayinda")
    if tab not in {key for key, _, _ in selectors.TABS}:
        tab = "yayinda"
    items, counts = selectors.my_listings(request.user, tab)
    tabs = [(key, label, counts[key]) for key, label, _ in selectors.TABS]
    return render(request, "listings/mine.html", {"items": items, "tabs": tabs, "tab": tab, "DRAFT": DRAFT, "REJECTED": REJECTED})


@require_GET
def districts_api(request):
    """İl seçilince ilçe listesini dolduran küçük JSON uç noktası."""
    province = next((p for p in catalog.provinces() if p.code == request.GET.get("province")), None)
    rows = catalog.districts_of(province) if province else []
    return json_ok([{"id": str(d.pk), "name": d.name, "has_coords": d.has_coords} for d in rows])


def listing_or_404(listing_id):
    listing = Listing.objects.filter(pk=listing_id).first()
    if listing is None:
        raise NotFound()
    return listing
