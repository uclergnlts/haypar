from django.urls import path

from . import views

urlpatterns = [
    path("islem/<uuid:listing_id>/mesaj/", views.start),
    path("mesajlar/", views.inbox),
    path("mesajlar/<uuid:thread_id>/", views.thread),
    path("mesajlar/<uuid:thread_id>/oku/", views.read),
    path("engelle/<uuid:user_id>/", views.block),
    path("bildirimler/", views.notifications),
    path("bildirimler/oku/", views.notifications_read),
    path("bildirimler/<uuid:notification_id>/ac/", views.notification_open),
]
