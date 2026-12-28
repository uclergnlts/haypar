from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from apps.core.models import BaseModel


class UserManager(BaseUserManager):
    def create_user(self, email, password=None, **extra):
        user = self.model(email=self.normalize(email), **extra)
        user.set_password(password)
        user.save()
        return user

    @staticmethod
    def normalize(email):
        return (email or "").strip().lower()

    def get_by_natural_key(self, email):
        return self.get(email=self.normalize(email))


class User(BaseModel, AbstractBaseUser):
    ROLES = [("member", "Üye"), ("mod", "Moderatör"), ("admin", "Yönetici")]
    STATUSES = [("active", "Etkin"), ("suspended", "Askıda"), ("closed", "Kapalı")]

    email = models.EmailField(unique=True, max_length=254)
    display_name = models.CharField(max_length=50)
    farm_name = models.CharField(max_length=80, blank=True)
    bio = models.CharField(max_length=300, blank=True)
    role = models.CharField(max_length=10, choices=ROLES, default="member")
    verified_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default="active")
    match_opt_in = models.BooleanField(default=True)
    notify_email = models.BooleanField(default=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    is_demo = models.BooleanField(default=False)

    objects = UserManager()
    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["display_name"]

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(email=Lower("email")), name="user_email_lower"),
            models.CheckConstraint(condition=Q(role__in=["member", "mod", "admin"]), name="user_role_valid"),
            models.CheckConstraint(condition=Q(status__in=["active", "suspended", "closed"]), name="user_status_valid"),
        ]

    def __str__(self):
        return self.display_name

    @property
    def is_active(self):
        return self.status == "active"

    @property
    def is_verified_member(self):
        return self.status == "active" and self.verified_at is not None

    @property
    def is_staff_role(self):
        return self.role in ("mod", "admin")

    @property
    def public_name(self):
        return self.farm_name or self.display_name


class OneTimeToken(BaseModel):
    """Doğrulama ve parola yenileme için tek kullanımlık, özetlenmiş belirteç."""

    PURPOSES = [("verify", "E-posta doğrulama"), ("reset", "Parola yenileme")]
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="tokens")
    purpose = models.CharField(max_length=10, choices=PURPOSES)
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
