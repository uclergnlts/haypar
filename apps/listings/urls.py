from django.urls import path

from . import views

urlpatterns = [
    path("", views.home),
    path("ilanlar/", views.sale_list),
    path("talepler/", views.want_list),
    path("ilan/<uuid:listing_id>/", views.sale_detail),
    path("ilan/<uuid:listing_id>/<str:slug>/", views.sale_detail),
    path("talep/<uuid:listing_id>/", views.want_detail),
    path("talep/<uuid:listing_id>/<str:slug>/", views.want_detail),
    path("uretici/<uuid:user_id>/", views.producer),
    path("kiyasla/", views.compare),
    path("islem/kiyasla/", views.compare_set),
    path("favoriler/", views.favorites),
    path("ilan-ver/", views.new_listing),
    path("hesabim/ilanlar/", views.my_listings),
    path("hesabim/ilanlar/<uuid:listing_id>/duzenle/", views.edit_listing),
    path("hesabim/ilanlar/<uuid:listing_id>/onay/", views.confirm_action),
    path("hesabim/ilanlar/<uuid:listing_id>/gonderildi/", views.submitted),
    path("islem/<uuid:listing_id>/medya/", views.media_upload),
    path("islem/<uuid:listing_id>/medya-duzenle/", views.media_edit),
    path("islem/<uuid:listing_id>/durum/", views.change_status),
    path("islem/<uuid:listing_id>/favori/", views.favorite),
    path("medya/<uuid:media_id>/<str:variant>/", views.media_file),
    path("api/ilceler/", views.districts_api),
]
