import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import BaseModel
from apps.listings.models import Listing
from apps.messaging.models import Message

REASONS = [
    ("wrong_price", "Yanlış fiyat"),
    ("misleading", "Yanıltıcı bilgi"),
    ("inappropriate", "Uygunsuz içerik"),
    ("fraud", "Dolandırıcılık şüphesi"),
    ("other", "Diğer"),
]


class Report(BaseModel):
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports")
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, null=True, blank=True, related_name="reports")
    message = models.ForeignKey(Message, on_delete=models.CASCADE, null=True, blank=True, related_name="reports")
    reason = models.CharField(max_length=20, choices=REASONS)
    note = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=[("open", "Açık"), ("resolved", "İşlem yapıldı"), ("dismissed", "Reddedildi")], default="open")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decision = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(listing__isnull=False, message__isnull=True) | Q(listing__isnull=True, message__isnull=False),
                name="report_single_target",
            ),
            models.UniqueConstraint(fields=["reporter", "listing"], condition=Q(status="open", listing__isnull=False), name="report_open_listing_once"),
            models.UniqueConstraint(fields=["reporter", "message"], condition=Q(status="open", message__isnull=False), name="report_open_message_once"),
        ]


class Appeal(BaseModel):
    """Gizlenen ilan için sahibinin itirazı. Kararı veren kişi dışında biri inceler."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="appeals")
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="appeals")
    original_actor_id = models.UUIDField(null=True, blank=True)
    note = models.CharField(max_length=1000)
    status = models.CharField(max_length=10, choices=[("open", "Açık"), ("upheld", "Karar korundu"), ("overturned", "Karar geri alındı")], default="open")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    decision = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["listing"], condition=Q(status="open"), name="appeal_open_once")]


class Audit(models.Model):
    """Yalnız eklenir. Güncelleme ve silme veritabanı tetikleyicisiyle de engellenir."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now_add=True)
    actor_id = models.UUIDField(null=True, blank=True)
    action = models.CharField(max_length=40)
    target_type = models.CharField(max_length=20)
    target_id = models.UUIDField()
    old_state = models.CharField(max_length=20, blank=True)
    new_state = models.CharField(max_length=20, blank=True)
    reason = models.CharField(max_length=500, blank=True)
    request_id = models.CharField(max_length=40, blank=True)

    class Meta:
        indexes = [models.Index(fields=["target_type", "target_id", "created_at"]), models.Index(fields=["created_at"])]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise TypeError("Denetim kaydı değiştirilemez.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Denetim kaydı silinemez.")
