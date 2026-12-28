from django.urls import path

from . import views

urlpatterns = [
    path("kayit/", views.register),
    path("giris/", views.login_view),
    path("cikis/", views.logout_view),
    path("dogrula/<str:token>/", views.verify),
    path("sifremi-unuttum/", views.forgot),
    path("sifre-yenile/<str:token>/", views.reset),
    path("hesabim/", views.account),
    path("hesabim/dogrulama-gonder/", views.resend_verification),
    path("hesabim/kapat/", views.close),
    path("hesabim/veri/", views.data_request),
]
