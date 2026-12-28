from django.urls import path

from . import views

urlpatterns = [
    path("yonetim/", views.dashboard),
    path("yonetim/iki-adim/", views.two_factor),
    path("yonetim/<slug:tab>/", views.dashboard_alias),
    path("yonetim/ilan/<uuid:listing_id>/", views.review),
    path("yonetim/sikayet/<uuid:report_id>/", views.report_decide),
    path("yonetim/itiraz/<uuid:appeal_id>/", views.appeal_decide),
    path("yonetim/uye/<uuid:user_id>/", views.user_status),
    path("bildir/", views.report),
    path("sikayet/<uuid:report_id>/", views.report_outcome),
    path("itiraz/<uuid:listing_id>/", views.appeal),
]
