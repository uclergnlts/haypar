import os
import uuid
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from .http import json_error, wants_json

PAGES = {
    "guvenlik": ("Güvenli alışveriş", "pages/guvenlik.html"),
    "kosullar": ("Kullanım koşulları", "pages/kosullar.html"),
    "cerezler": ("Çerez politikası", "pages/cerezler.html"),
    "kurallar": ("İlan yayın kuralları", "pages/kurallar.html"),
    "gizlilik": ("KVKK aydınlatma metni", "pages/gizlilik.html"),
    "iletisim": ("İletişim ve başvuru", "pages/iletisim.html"),
}


@require_GET
def page(request, slug):
    title, template = PAGES[slug]
    return render(request, template, {"title": title, "rules_version": settings.RULES_VERSION})


def csrf_failure(request, reason=""):
    if wants_json(request):
        return json_error("csrf_failed", 403, message="Güvenlik doğrulaması başarısız. Sayfayı yenileyip tekrar dene.")
    return render(request, "errors/error.html", {"status": 403, "csrf": True}, status=403)


def not_found(request, exception=None):
    if wants_json(request):
        return json_error("not_found", 404)
    return render(request, "errors/error.html", {"status": 404}, status=404)


def server_error(request):
    if wants_json(request):
        return json_error("server_error", 500)
    return render(request, "errors/error.html", {"status": 500}, status=500)


@require_GET
def health_live(request):
    """Yalnız süreç ayakta mı."""
    return HttpResponse("ok", content_type="text/plain")


@require_GET
def health_ready(request):
    """Veritabanı, migration, medya yazımı ve worker kalp atışı. Dışarıya yalnız 200 ya da 503."""
    from apps.insights.services import worker_alive

    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        if MigrationExecutor(connection).migration_plan(MigrationExecutor(connection).loader.graph.leaf_nodes()):
            raise RuntimeError("migration")
        probe = Path(settings.MEDIA_ROOT) / f".probe-{uuid.uuid4().hex}"
        probe.parent.mkdir(parents=True, exist_ok=True)
        probe.write_bytes(b"ok")
        os.remove(probe)
        if not worker_alive():
            raise RuntimeError("worker")
    except Exception:  # noqa: BLE001 - ayrıntı dışarı verilmez
        return HttpResponse("unavailable", status=503, content_type="text/plain")
    return HttpResponse("ready", content_type="text/plain")


@require_GET
def robots(request):
    if not settings.IS_PRODUCTION:
        body = "User-agent: *\nDisallow: /\n"
    else:
        private = ["/hesabim/", "/mesajlar/", "/bildirimler/", "/favoriler/", "/yonetim/", "/islem/", "/kiyasla/", "/giris/", "/kayit/", "/medya/"]
        body = "User-agent: *\n" + "".join(f"Disallow: {p}\n" for p in private) + f"Sitemap: {settings.PUBLIC_ORIGIN}/sitemap.xml\n"
    return HttpResponse(body, content_type="text/plain; charset=utf-8")


@require_GET
def sitemap(request):
    """Yalnız aktif ilanlar ve sabit sayfalar."""
    from apps.listings.selectors import public

    urls = ["/", "/ilanlar/", "/talepler/", "/guvenlik/", "/kosullar/", "/kurallar/", "/gizlilik/", "/cerezler/", "/iletisim/"]
    rows = []
    if settings.IS_PRODUCTION:
        for listing in public().only("id", "slug", "kind", "updated_at").order_by("-published_at")[:20000]:
            rows.append((listing.get_absolute_url(), listing.updated_at.date().isoformat()))
    parts = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    parts += [f"<url><loc>{settings.PUBLIC_ORIGIN}{u}</loc></url>" for u in urls]
    parts += [f"<url><loc>{settings.PUBLIC_ORIGIN}{u}</loc><lastmod>{d}</lastmod></url>" for u, d in rows]
    parts.append("</urlset>")
    return HttpResponse("\n".join(parts), content_type="application/xml; charset=utf-8")


@require_GET
def manifest(request):
    return JsonResponse(
        {
            "name": settings.BRAND_NAME,
            "short_name": settings.BRAND_NAME,
            "start_url": "/",
            "display": "standalone",
            "background_color": "#FFFFFF",
            "theme_color": "#FFFFFF",
            "lang": "tr",
            "icons": [
                {"src": "/static/img/logo.svg", "sizes": "any", "type": "image/svg+xml"},
                {"src": "/static/img/icon-512.png", "sizes": "512x512", "type": "image/png"},
            ],
        }
    )
