from django.conf import settings


def site(request):
    user = getattr(request, "user", None)
    unread_messages = unread_notifications = 0
    if user is not None and user.is_authenticated:
        from apps.messaging import selectors

        unread_messages, unread_notifications = selectors.unread_counts(user)
    return {
        "BRAND": settings.BRAND_NAME,
        "DEMO": settings.DEMO_ENABLED,
        "APP_ENV": settings.APP_ENV,
        "SUPPORT_EMAIL": settings.SUPPORT_EMAIL,
        "SUPPORT_PHONE": settings.SUPPORT_PHONE,
        "SUPPORT_PHONE_TEL": "+9" + "".join(c for c in settings.SUPPORT_PHONE if c.isdigit()),
        "OPERATOR_NAME": settings.OPERATOR_NAME,
        "OPERATOR_PLACE": settings.OPERATOR_PLACE,
        "HOSTING_PROVIDER": settings.HOSTING_PROVIDER,
        "MAIL_PROVIDER": settings.MAIL_PROVIDER,
        "TRANSFER_NOTE": settings.TRANSFER_NOTE,
        "RETENTION_DAYS": settings.RETENTION_DAYS,
        "PUBLIC_ORIGIN": settings.PUBLIC_ORIGIN,
        "unread_messages": unread_messages,
        "unread_notifications": unread_notifications,
        "noindex": getattr(request, "noindex", False) or not settings.IS_PRODUCTION,
    }
