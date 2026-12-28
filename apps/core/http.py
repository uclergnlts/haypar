"""HTML ve JSON için ortak yanıt yardımcıları."""

import json
import uuid

from django.http import HttpResponseRedirect, JsonResponse
from django.utils.http import url_has_allowed_host_and_scheme

from .errors import BadRequest
from .middleware import current_request_id


def wants_json(request):
    accept = request.headers.get("Accept", "")
    return "application/json" in accept and "text/html" not in accept


def json_ok(data=None, meta=None, status=200):
    return JsonResponse({"data": data if data is not None else {}, "meta": meta or {}}, status=status)


def json_error(code, status, fields=None, message=None, headers=None):
    body = {"error": {"code": code, "fields": fields or {}, "request_id": current_request_id()}}
    if message:
        body["error"]["message"] = message
    response = JsonResponse(body, status=status)
    for key, value in (headers or {}).items():
        response[key] = value
    return response


def see_other(url):
    response = HttpResponseRedirect(url)
    response.status_code = 303
    return response


def payload(request):
    """Form veya JSON gövdesini sözlük olarak döndürür."""
    if request.content_type == "application/json":
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError) as exc:
            raise BadRequest("Gövde geçerli JSON değil.", code="bad_json") from exc
        if not isinstance(data, dict):
            raise BadRequest("JSON gövdesi nesne olmalı.", code="bad_json")
        return data
    return request.POST


def get_uuid(data, key, required=True):
    value = data.get(key)
    if value in (None, ""):
        if required:
            raise BadRequest(f"{key} gerekli.", code="missing_" + key)
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise BadRequest(f"{key} geçerli bir kimlik değil.", code="bad_" + key) from exc


def get_int(data, key, required=True):
    value = data.get(key)
    if value in (None, ""):
        if required:
            raise BadRequest(f"{key} gerekli.", code="missing_" + key)
        return None
    try:
        return int(str(value))
    except ValueError as exc:
        raise BadRequest(f"{key} tam sayı olmalı.", code="bad_" + key) from exc


def get_bool(data, key, default=None):
    value = data.get(key)
    if value is None or value == "":
        if default is None:
            raise BadRequest(f"{key} gerekli.", code="missing_" + key)
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "on", "yes"}:
        return True
    if text in {"0", "false", "off", "no"}:
        return False
    raise BadRequest(f"{key} true ya da false olmalı.", code="bad_" + key)


def safe_next(request, fallback="/"):
    """Yalnız yerel yollara dönüşe izin verir."""
    target = request.POST.get("next") or request.GET.get("next") or ""
    if (
        target.startswith("/")
        and not target.startswith("//")
        and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()})
    ):
        return target
    return fallback
