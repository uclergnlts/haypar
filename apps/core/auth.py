"""Görünümler için erişim kapıları. Yetki kuralının kendisi servislerdedir."""

from functools import wraps
from urllib.parse import quote

from django.http import HttpResponseRedirect

from .errors import AuthRequired, Forbidden
from .http import wants_json


def login_required(view):
    @wraps(view)
    def inner(request, *args, **kwargs):
        if not request.user.is_authenticated:
            raise AuthRequired()
        request.noindex = True
        return view(request, *args, **kwargs)

    return inner


def member_required(view):
    """Giriş yapmış ve e-postası doğrulanmış üye."""

    @wraps(view)
    def inner(request, *args, **kwargs):
        if not request.user.is_authenticated:
            raise AuthRequired()
        request.noindex = True
        if not request.user.is_verified_member:
            if wants_json(request):
                raise Forbidden("Önce e-posta adresini doğrulamalısın.", code="unverified")
            return HttpResponseRedirect("/hesabim/?dogrulama=1&next=" + quote(request.get_full_path()))
        return view(request, *args, **kwargs)

    return inner


def staff_required(admin_only=False):
    """Moderatör veya yönetici, ayrıca ikinci faktör doğrulanmış oturum."""

    def decorator(view):
        @wraps(view)
        def inner(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                raise AuthRequired()
            request.noindex = True
            if not user.is_verified_member or user.role not in ("mod", "admin"):
                raise Forbidden()
            if admin_only and user.role != "admin":
                raise Forbidden("Bu bölüm yalnız yöneticiye açık.")
            if not user.is_verified():
                if wants_json(request):
                    raise Forbidden("İkinci adım doğrulaması gerekli.", code="otp_required")
                return HttpResponseRedirect("/yonetim/iki-adim/?next=" + quote(request.get_full_path()))
            return view(request, *args, **kwargs)

        return inner

    return decorator
