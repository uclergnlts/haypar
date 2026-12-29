import logging
from datetime import timedelta

from django.utils import timezone

from .models import Job, RateCounter
from .services import alert_admins, enqueue, handler, operational_warnings

log = logging.getLogger("haypar.jobs")


@handler("tick.minute")
def minute(payload):
    now = timezone.now()
    enqueue("mail.digest", "mail-digest:" + now.strftime("%Y%m%d%H%M"))


@handler("tick.hour")
def hour(payload):
    now = timezone.now()
    stamp = now.strftime("%Y%m%d%H")
    enqueue("listings.expire", "expire:" + stamp)
    enqueue("accounts.retention", "retention:" + now.strftime("%Y%m%d"))
    Job.objects.filter(state="done", updated_at__lt=now - timedelta(days=7)).delete()
    RateCounter.objects.filter(window_start__lt=int(now.timestamp()) - 2 * 86400).delete()
    warnings = operational_warnings()
    for text in warnings:
        log.warning("işletim uyarısı: %s", text)
    if warnings:
        import uuid

        alert_admins("ops:" + stamp, uuid.uuid5(uuid.NAMESPACE_URL, "ops:" + stamp))
