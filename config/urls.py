from django.urls import include, path

from apps.core import views as core

handler404 = "apps.core.views.not_found"
handler500 = "apps.core.views.server_error"

urlpatterns = [
    path("health/live", core.health_live),
    path("health/ready", core.health_ready),
    path("robots.txt", core.robots),
    path("sitemap.xml", core.sitemap),
    path("manifest.webmanifest", core.manifest),
    path("guvenlik/", core.page, {"slug": "guvenlik"}),
    path("kosullar/", core.page, {"slug": "kosullar"}),
    path("cerezler/", core.page, {"slug": "cerezler"}),
    path("kurallar/", core.page, {"slug": "kurallar"}),
    path("gizlilik/", core.page, {"slug": "gizlilik"}),
    path("iletisim/", core.page, {"slug": "iletisim"}),
    path("", include("apps.accounts.urls")),
    path("", include("apps.moderation.urls")),
    path("", include("apps.messaging.urls")),
    path("", include("apps.listings.urls")),
]
