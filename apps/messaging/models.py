from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.models import BaseModel
from apps.listings.models import Listing


class Block(BaseModel):
    blocker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocks_made")
    blocked = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="blocks_received")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["blocker", "blocked"], name="block_unique"),
            models.CheckConstraint(condition=~Q(blocker=F("blocked")), name="block_not_self"),
        ]


class Thread(BaseModel):
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="threads")
    initiator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="threads_started")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="threads_owned")
    offer_listing = models.ForeignKey(Listing, on_delete=models.SET_NULL, null=True, blank=True, related_name="offer_threads")
    last_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["listing", "initiator"], name="thread_unique_initiator"),
            models.CheckConstraint(condition=~Q(initiator=F("owner")), name="thread_not_self"),
        ]
        indexes = [models.Index(fields=["owner", "last_at"]), models.Index(fields=["initiator", "last_at"])]

    def other(self, user):
        return self.owner if user.pk == self.initiator_id else self.initiator


class Message(BaseModel):
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name="messages")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    body = models.CharField(max_length=1500)
    client_uuid = models.UUIDField()
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["author", "client_uuid"], name="message_unique_client")]
        indexes = [models.Index(fields=["thread", "created_at", "id"], name="message_thread_idx")]


class Notification(BaseModel):
    TYPES = {
        "message": "Yeni mesajın var",
        "offer": "Alım talebine yeni bir teklif geldi",
        "match": "Alım talebine uyan yeni bir ilan var",
        "approved": "İlanın onaylandı ve yayında",
        "rejected": "İlanın için düzeltme istendi",
        "hidden": "İlanın yayından kaldırıldı",
        "report_result": "Şikâyetin sonuçlandı",
        "report_action": "Bir içeriğin hakkında işlem yapıldı",
        "appeal_result": "İtirazın sonuçlandı",
        "system": "Sistem uyarısı",
    }
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    type = models.CharField(max_length=20)
    object_id = models.UUIDField()
    event_key = models.CharField(max_length=120)
    read_at = models.DateTimeField(null=True, blank=True)
    emailed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "event_key"], name="notification_unique_event")]
        indexes = [models.Index(fields=["user", "read_at"], name="notification_user_idx")]

    @property
    def text(self):
        return self.TYPES.get(self.type, "Bildirim")
