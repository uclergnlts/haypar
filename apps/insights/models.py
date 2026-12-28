from django.db import models

from apps.core.models import BaseModel


class Job(BaseModel):
    STATES = [("queued", "Sırada"), ("running", "Çalışıyor"), ("done", "Bitti"), ("failed", "Başarısız")]
    event_key = models.CharField(max_length=160, unique=True)
    kind = models.CharField(max_length=40)
    payload = models.JSONField(default=dict)
    run_at = models.DateTimeField()
    lease_until = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    state = models.CharField(max_length=10, choices=STATES, default="queued")
    error_code = models.CharField(max_length=80, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "run_at"], name="job_state_idx")]


class Event(BaseModel):
    """Ölçüm olayı. Mesaj içeriği ya da iletişim verisi taşımaz."""

    name = models.CharField(max_length=40)
    listing_id = models.UUIDField(null=True, blank=True)
    actor_id = models.UUIDField(null=True, blank=True)
    at = models.DateTimeField()
    demo = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["name", "at"]), models.Index(fields=["listing_id", "name"])]


class RateCounter(models.Model):
    key = models.CharField(max_length=64)
    window_start = models.BigIntegerField()
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["key", "window_start"], name="ratecounter_window")]


class Heartbeat(models.Model):
    name = models.CharField(max_length=20, unique=True)
    at = models.DateTimeField()
