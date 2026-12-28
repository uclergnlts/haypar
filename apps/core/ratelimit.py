"""Veritabanında tutulan sabit pencereli ortak sayaç."""

import hashlib
import ipaddress
import time

from django.conf import settings
from django.db import connection

from .errors import RateLimited


def client_ip(request):
    """Yalnız yetkili proxy arkasındaysa X-Forwarded-For başlığına güvenir."""
    remote = request.META.get("REMOTE_ADDR", "") or "0.0.0.0"  # noqa: S104
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded and _trusted(remote):
        for hop in reversed([h.strip() for h in forwarded.split(",")]):
            if hop and not _trusted(hop):
                return hop
    return remote


def _trusted(address):
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    for item in settings.TRUSTED_PROXIES:
        try:
            if ip in ipaddress.ip_network(item, strict=False):
                return True
        except ValueError:
            continue
    return False


def hit(name, subject, message=None):
    """Sayacı artırır, sınır aşılırsa RateLimited fırlatır."""
    limit, window = settings.RATE_LIMITS[name]
    now = int(time.time())
    start = now - now % window
    key = hashlib.sha256(f"{name}:{subject}".encode()).hexdigest()
    with connection.cursor() as cur:
        cur.execute(
            "INSERT INTO insights_ratecounter (key, window_start, count) VALUES (%s, %s, 1) "
            "ON CONFLICT (key, window_start) DO UPDATE SET count = insights_ratecounter.count + 1 RETURNING count",
            [key, start],
        )
        count = cur.fetchone()[0]
    if count > limit:
        raise RateLimited(start + window - now, message)
    return count


def peek(name, subject):
    limit, window = settings.RATE_LIMITS[name]
    now = int(time.time())
    start = now - now % window
    key = hashlib.sha256(f"{name}:{subject}".encode()).hexdigest()
    with connection.cursor() as cur:
        cur.execute("SELECT count FROM insights_ratecounter WHERE key=%s AND window_start=%s", [key, start])
        row = cur.fetchone()
    if row and row[0] >= limit:
        raise RateLimited(start + window - now)
