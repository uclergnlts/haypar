import contextvars
import logging
import uuid
from urllib.parse import quote

from django.conf import settings
from django.shortcuts import render

from .errors import AppError, AuthRequired, RateLimited

_request_id = contextvars.ContextVar("request_id", default="-")
log = logging.getLogger("haypar")


def current_request_id():
    return _request_id.get()


def set_request_id(value):
    _request_id.set(value)


class RequestIdFilter(logging.Filter):
    def filter(self, record):
        record.request_id = _request_id.get()
        return True


class RequestContextMiddleware:
    """İstek kimliği ve güvenlik başlıklarını ekler."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        rid = uuid.uuid4().hex
        _request_id.set(rid)
        request.request_id = rid
        response = self.get_response(request)
        response["X-Request-ID"] = rid
        response.setdefault("Content-Security-Policy", settings.CONTENT_SECURITY_POLICY)
        response.setdefault("Permissions-Policy", "geolocation=(), camera=(), microphone=()")
        if not settings.IS_PRODUCTION or getattr(request, "noindex", False):
            response.setdefault("X-Robots-Tag", "noindex, nofollow")
        if request.user.is_authenticated if hasattr(request, "user") else False:
            response.setdefault("Cache-Control", "private, no-store")
        return response


class AppErrorMiddleware:
    """Servis hatalarını JSON veya Türkçe hata sayfasına çevirir."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exc):
        if not isinstance(exc, AppError):
            return None
        from .http import json_error, wants_json

        headers = {}
        if isinstance(exc, RateLimited):
            headers["Retry-After"] = str(exc.retry_after)
        if wants_json(request):
            return json_error(exc.code, exc.status, exc.fields, exc.message, headers)
        if isinstance(exc, AuthRequired):
            from django.http import HttpResponseRedirect

            return HttpResponseRedirect(f"{settings.LOGIN_URL}?next={quote(request.get_full_path())}")
        response = render(
            request,
            "errors/error.html",
            {"status": exc.status, "error": exc, "retry_after": getattr(exc, "retry_after", None)},
            status=exc.status,
        )
        for key, value in headers.items():
            response[key] = value
        return response
