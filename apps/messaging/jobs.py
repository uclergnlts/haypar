import logging
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db.models import Count
from django.utils import timezone

from apps.accounts.models import User
from apps.insights.services import handler

from .models import Notification

log = logging.getLogger("haypar.jobs")


@handler("mail.digest")
def digest(payload):
    """Okunmamış bildirimleri tercih açıksa e-postayla hatırlatır. Hata gizlenmez, iş yeniden denenir."""
    now = timezone.now()
    pending = Notification.objects.filter(read_at__isnull=True, emailed_at__isnull=True, created_at__lte=now - timedelta(seconds=45))
    rows = pending.values("user_id").annotate(n=Count("id"))
    users = {u.pk: u for u in User.objects.filter(pk__in=[r["user_id"] for r in rows])}
    failures = 0
    for row in rows:
        user = users.get(row["user_id"])
        mine = pending.filter(user_id=row["user_id"])
        if user is None or not user.notify_email or not user.is_verified_member or user.is_demo:
            mine.update(emailed_at=now)
            continue
        body = (
            f"Merhaba {user.display_name},\n\n{settings.BRAND_NAME} hesabında {row['n']} okunmamış bildirimin var.\n"
            f"Görmek için: {settings.PUBLIC_ORIGIN}/bildirimler/\n\n"
            "Bu e-postaları Hesabım sayfasındaki bildirim tercihinden kapatabilirsin.\n"
        )
        try:
            send_mail(f"{settings.BRAND_NAME} | Okunmamış bildirimin var", body, settings.FROM_EMAIL, [user.email])
        except Exception as exc:  # noqa: BLE001
            failures += 1
            log.error("bildirim e-postası gönderilemedi hata=%s", type(exc).__name__)
            continue
        mine.update(emailed_at=now)
    if failures:
        raise RuntimeError("mail_failed")
