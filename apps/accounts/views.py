import json

from django.contrib import messages
from django.contrib.auth import login, logout
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from apps.core import ratelimit
from apps.core.auth import login_required
from apps.core.errors import FieldErrors
from apps.core.forms import apply_errors, invalid
from apps.core.http import json_ok, payload, safe_next, see_other, wants_json
from apps.messaging.models import Block

from . import services
from .forms import ForgotForm, LoginForm, PasswordConfirmForm, ProfileForm, RegisterForm, ResetForm


@require_http_methods(["GET", "POST"])
def register(request):
    request.noindex = True
    if request.user.is_authenticated:
        return redirect(safe_next(request, "/hesabim/"))
    next_path = safe_next(request, "")
    form = RegisterForm(payload(request) if request.method == "POST" else None)
    context = {"next": next_path}
    if request.method == "GET":
        return render(request, "accounts/register.html", {**context, "form": form})
    if not form.is_valid():
        return invalid(request, form, "accounts/register.html", context)
    ratelimit.hit("register", f"ip:{ratelimit.client_ip(request)}")
    mail_error = None
    try:
        user = services.register(form.cleaned_data, next_path)
    except services.MailFailed as exc:
        if wants_json(request):
            raise
        mail_error = exc.message
        user = None
    if user is not None:
        login(request, user)
    if wants_json(request):
        return json_ok({"registered": True}, status=201)
    return render(request, "accounts/check_email.html", {"mail_error": mail_error, "email": form.cleaned_data["email"]}, status=201)


@require_http_methods(["GET", "POST"])
def login_view(request):
    request.noindex = True
    next_path = safe_next(request, "/")
    if request.user.is_authenticated:
        return redirect(next_path)
    form = LoginForm(payload(request) if request.method == "POST" else None)
    context = {"next": next_path if next_path != "/" else ""}
    if request.method == "GET":
        return render(request, "accounts/login.html", {**context, "form": form})
    if not form.is_valid():
        return invalid(request, form, "accounts/login.html", context)
    try:
        user = services.login_check(request, form.cleaned_data["email"], form.cleaned_data["password"])
    except FieldErrors as exc:
        if wants_json(request):
            raise
        apply_errors(form, exc)
        return invalid(request, form, "accounts/login.html", context)
    login(request, user)
    if wants_json(request):
        return json_ok({"id": str(user.pk), "verified": bool(user.verified_at)})
    return see_other(next_path)


@require_POST
def logout_view(request):
    logout(request)
    if wants_json(request):
        return json_ok({"logged_out": True})
    return see_other("/")


@require_http_methods(["GET", "POST"])
def verify(request, token):
    request.noindex = True
    next_path = safe_next(request, "/hesabim/")
    if request.method == "GET":
        services.find_token(token, "verify")
        return render(request, "accounts/verify.html", {"token": token, "next": next_path})
    user = services.verify_email(token)
    if not request.user.is_authenticated:
        login(request, user)
    if wants_json(request):
        return json_ok({"verified": True})
    messages.success(request, "E-posta adresin doğrulandı.")
    return see_other(next_path)


@require_POST
@login_required
def resend_verification(request):
    services.send_verification(request.user, safe_next(request, ""))
    if wants_json(request):
        return json_ok({"sent": True}, status=202)
    messages.success(request, "Doğrulama e-postası gönderildi. Gelen kutunu kontrol et.")
    return see_other("/hesabim/")


@require_http_methods(["GET", "POST"])
def forgot(request):
    request.noindex = True
    form = ForgotForm(payload(request) if request.method == "POST" else None)
    if request.method == "GET":
        return render(request, "accounts/forgot.html", {"form": form})
    if not form.is_valid():
        return invalid(request, form, "accounts/forgot.html")
    ratelimit.hit("forgot", f"ip:{ratelimit.client_ip(request)}")
    mail_error = None
    try:
        services.request_reset(form.cleaned_data["email"])
    except services.MailFailed as exc:
        if wants_json(request):
            raise
        mail_error = exc.message
    if wants_json(request):
        return json_ok({"accepted": True}, status=202)
    return render(request, "accounts/forgot_done.html", {"mail_error": mail_error})


@require_http_methods(["GET", "POST"])
def reset(request, token):
    request.noindex = True
    services.find_token(token, "reset")
    form = ResetForm(payload(request) if request.method == "POST" else None)
    context = {"token": token}
    if request.method == "GET":
        return render(request, "accounts/reset.html", {**context, "form": form})
    if not form.is_valid():
        return invalid(request, form, "accounts/reset.html", context)
    services.reset_password(token, form.cleaned_data["password"])
    logout(request)
    if wants_json(request):
        return json_ok({"reset": True})
    messages.success(request, "Parolan yenilendi. Yeni parolanla giriş yapabilirsin.")
    return see_other("/giris/")


def _account_context(request):
    blocks = Block.objects.filter(blocker=request.user).select_related("blocked").order_by("-created_at")
    return {"blocks": blocks, "needs_verification": request.GET.get("dogrulama") == "1", "next": safe_next(request, "")}


@require_http_methods(["GET", "POST"])
@login_required
def account(request):
    user = request.user
    initial = {f: getattr(user, f) for f in ("display_name", "farm_name", "bio", "match_opt_in", "notify_email")}
    if request.method == "GET":
        return render(request, "accounts/account.html", {**_account_context(request), "form": ProfileForm(initial=initial)})
    form = ProfileForm(payload(request))
    if not form.is_valid():
        return invalid(request, form, "accounts/account.html", _account_context(request))
    services.update_profile(user, form.cleaned_data)
    if wants_json(request):
        return json_ok({"saved": True})
    messages.success(request, "Profilin kaydedildi.")
    return see_other("/hesabim/")


@require_http_methods(["GET", "POST"])
@login_required
def close(request):
    form = PasswordConfirmForm(payload(request) if request.method == "POST" else None)
    if request.method == "GET":
        return render(request, "accounts/close.html", {"form": form})
    if not form.is_valid():
        return invalid(request, form, "accounts/close.html")
    try:
        services.close_account(request.user, form.cleaned_data["password"])
    except FieldErrors as exc:
        if wants_json(request):
            raise
        apply_errors(form, exc)
        return invalid(request, form, "accounts/close.html")
    logout(request)
    if wants_json(request):
        return json_ok({"closed": True})
    return render(request, "accounts/closed.html")


@require_http_methods(["GET", "POST"])
@login_required
def data_request(request):
    form = PasswordConfirmForm(payload(request) if request.method == "POST" else None)
    if request.method == "GET":
        return render(request, "accounts/data.html", {"form": form})
    if not form.is_valid():
        return invalid(request, form, "accounts/data.html")
    try:
        data = services.export_data(request.user, form.cleaned_data["password"])
    except FieldErrors as exc:
        if wants_json(request):
            raise
        apply_errors(form, exc)
        return invalid(request, form, "accounts/data.html")
    if wants_json(request):
        return json_ok(data)
    response = HttpResponse(json.dumps(data, ensure_ascii=False, indent=2), content_type="application/json; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="verilerim.json"'
    return response
