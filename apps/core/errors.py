"""Servislerin fırlattığı, HTML ve JSON yanıtına ortak çevrilen hatalar."""


class AppError(Exception):
    status = 400
    code = "bad_request"
    message = "İstek anlaşılamadı."

    def __init__(self, message=None, code=None, fields=None):
        super().__init__(message or self.message)
        self.message = message or self.message
        self.code = code or self.code
        self.fields = fields or {}


class BadRequest(AppError):
    pass


class AuthRequired(AppError):
    status = 401
    code = "auth_required"
    message = "Bu işlem için giriş yapmalısın."


class Forbidden(AppError):
    status = 403
    code = "forbidden"
    message = "Bu işlem için yetkin yok."


class NotFound(AppError):
    status = 404
    code = "not_found"
    message = "Aradığın sayfa bulunamadı."


class Conflict(AppError):
    status = 409
    code = "conflict"
    message = "Kayıt bu işleme uygun durumda değil ya da başka bir yerde değişti."


class FieldErrors(AppError):
    status = 422
    code = "invalid_fields"
    message = "Bazı alanlar hatalı."

    def __init__(self, fields, message=None, code=None):
        clean = {k: ([v] if isinstance(v, str) else list(v)) for k, v in fields.items()}
        super().__init__(message, code, clean)


class RateLimited(AppError):
    status = 429
    code = "rate_limited"
    message = "Çok fazla deneme yaptın. Biraz sonra tekrar dene."

    def __init__(self, retry_after, message=None):
        super().__init__(message)
        self.retry_after = max(1, int(retry_after))
