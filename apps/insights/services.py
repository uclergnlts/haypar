"""PostgreSQL kuyruğu, ölçüm olayları ve işletim uyarıları."""

import logging
import shutil
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Event, Heartbeat, Job

log = logging.getLogger("haypar.jobs")
LEASE = timedelta(minutes=10)
RETRY_MINUTES = (1, 5, 30)
HANDLERS = {}


def handler(kind):
    def register(func):
        HANDLERS[kind] = func
        return func

    return register


def enqueue(kind, event_key, payload=None, run_at=None):
    """Yazımla aynı transaction içinde iş kaydı açar. Aynı anahtar ikinci kez iş üretmez."""
    job, _ = Job.objects.get_or_create(
        event_key=event_key[:160],
        defaults={"kind": kind, "payload": payload or {}, "run_at": run_at or timezone.now()},
    )
    return job


def record_event(name, listing=None, actor=None, demo=None):
    is_demo = demo if demo is not None else bool((listing and listing.is_demo) or (actor and actor.is_demo))
    Event.objects.create(
        name=name,
        listing_id=listing.pk if listing else None,
        actor_id=actor.pk if actor else None,
        at=timezone.now(),
        demo=is_demo,
    )


def _claim(now):
    """Kısa transaction ile tek iş kiralar."""
    with transaction.atomic():
        job = (
            Job.objects.select_for_update(skip_locked=True)
            .filter(state="queued", run_at__lte=now)
            .order_by("run_at", "id")
            .first()
        )
        if job is None:
            job = (
                Job.objects.select_for_update(skip_locked=True)
                .filter(state="running", lease_until__lte=now)
                .order_by("lease_until")
                .first()
            )
        if job is None:
            return None
        job.state = "running"
        job.lease_until = now + LEASE
        job.attempts += 1
        job.save(update_fields=["state", "lease_until", "attempts", "updated_at"])
        return job


def _finish(job, error=None):
    now = timezone.now()
    if error is None:
        Job.objects.filter(pk=job.pk).update(state="done", lease_until=None, error_code="", updated_at=now)
        return
    code = (getattr(error, "code", None) or type(error).__name__)[:80]
    if job.attempts > len(RETRY_MINUTES):
        Job.objects.filter(pk=job.pk).update(state="failed", lease_until=None, error_code=code, updated_at=now)
        log.error("iş kalıcı olarak başarısız kind=%s job=%s code=%s", job.kind, job.pk, code)
        alert_admins(f"job-failed:{job.pk}", job.pk)
    else:
        delay = timedelta(minutes=RETRY_MINUTES[job.attempts - 1])
        Job.objects.filter(pk=job.pk).update(
            state="queued", lease_until=None, error_code=code, run_at=now + delay, updated_at=now
        )
        log.warning("iş yeniden denenecek kind=%s job=%s deneme=%s code=%s", job.kind, job.pk, job.attempts, code)


def run_one(now=None):
    """Sıradaki tek işi çalıştırır. İş yoksa False döner."""
    load_handlers()
    job = _claim(now or timezone.now())
    if job is None:
        return False
    func = HANDLERS.get(job.kind)
    try:
        if func is None:
            raise LookupError(f"bilinmeyen iş türü {job.kind}")
        func(job.payload)
    except Exception as exc:  # noqa: BLE001 - iş hatası kuyruğu durdurmamalı
        log.exception("iş hatası kind=%s", job.kind)
        _finish(job, exc)
    else:
        _finish(job)
    return True


def run_due(limit=200, now=None):
    count = 0
    while count < limit and run_one(now):
        count += 1
    return count


def schedule_periodic(now=None):
    now = now or timezone.now()
    enqueue("tick.minute", "tick-minute:" + now.strftime("%Y%m%d%H%M"), run_at=now)
    enqueue("tick.hour", "tick-hour:" + now.strftime("%Y%m%d%H"), run_at=now)


def beat():
    Heartbeat.objects.update_or_create(name="worker", defaults={"at": timezone.now()})


def worker_alive(max_age=120):
    row = Heartbeat.objects.filter(name="worker").first()
    return bool(row and (timezone.now() - row.at).total_seconds() <= max_age)


def alert_admins(event_key, object_id):
    from apps.accounts.models import User
    from apps.messaging.services import notify

    for admin in User.objects.filter(role="admin", status="active"):
        notify(admin, "system", object_id, event_key)


def operational_warnings():
    """Yönetim ekranı ve saatlik iş için uyarı listesi."""
    now = timezone.now()
    warnings = []
    stale = Job.objects.filter(state__in=["queued", "running"], run_at__lte=now - timedelta(minutes=5)).count()
    if stale:
        warnings.append(f"{stale} iş 5 dakikadan uzun süredir bekliyor.")
    failed = Job.objects.filter(state="failed").count()
    if failed:
        warnings.append(f"{failed} iş kalıcı olarak başarısız.")
    if not worker_alive():
        warnings.append("Worker son 2 dakikadır kalp atışı göndermedi.")
    try:
        usage = shutil.disk_usage(settings.MEDIA_ROOT)
        if usage.used / usage.total >= 0.8:
            warnings.append("Medya diski %80 doluluğu geçti.")
    except OSError:
        warnings.append("Medya diski okunamıyor.")
    from pathlib import Path

    backups = sorted(Path(settings.BACKUP_DIR).glob("*.enc")) if Path(settings.BACKUP_DIR).exists() else []
    if settings.IS_PRODUCTION and (not backups or now.timestamp() - backups[-1].stat().st_mtime > 26 * 3600):
        warnings.append("Son 26 saatte başarılı yedek yok.")
    return warnings


def load_handlers():
    """İş işleyicilerini kaydeden modülleri içe aktarır."""
    import apps.accounts.jobs  # noqa: F401
    import apps.insights.jobs  # noqa: F401
    import apps.listings.jobs  # noqa: F401
    import apps.messaging.jobs  # noqa: F401
