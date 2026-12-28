from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.insights.models import Event
from apps.insights.services import handler

from . import services
from .models import OneTimeToken


@handler("accounts.retention")
def retention(payload):
    now = timezone.now()
    services.purge_closed(now)
    OneTimeToken.objects.filter(expires_at__lt=now - timedelta(days=7)).delete()
    Event.objects.filter(at__lt=now - timedelta(days=max(settings.RETENTION_DAYS, 60))).delete()
