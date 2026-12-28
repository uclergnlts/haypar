from fractions import Fraction

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.catalog.models import MAMMAL, Breed, District, Species
from apps.core.models import BaseModel

SALE, WANT = "sale", "want"
DRAFT, PENDING, ACTIVE, REJECTED = "draft", "pending", "active", "rejected"
SOLD, FULFILLED, WITHDRAWN, EXPIRED, HIDDEN, DELETED = "sold", "fulfilled", "withdrawn", "expired", "hidden", "deleted"

STATUS_LABELS = {
    DRAFT: "Taslak",
    PENDING: "İnceleniyor",
    ACTIVE: "Yayında",
    REJECTED: "Düzeltme gerekli",
    SOLD: "Satıldı",
    FULFILLED: "Talep karşılandı",
    WITHDRAWN: "Geri çekildi",
    EXPIRED: "Süresi doldu",
    HIDDEN: "Yayından kaldırıldı",
    DELETED: "Silindi",
}
PURPOSES = [("breeding", "Damızlık"), ("meat", "Besi / et"), ("milk", "Süt"), ("egg", "Yumurta"), ("other", "Diğer")]
SEXES = [("female", "Dişi"), ("male", "Erkek"), ("mixed", "Karışık"), ("any", "Fark etmez")]
RADII = (25, 50, 100, 250)


class Listing(BaseModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="listings")
    kind = models.CharField(max_length=4, choices=[(SALE, "Satılık"), (WANT, "Alım talebi")])
    status = models.CharField(max_length=10, choices=list(STATUS_LABELS.items()), default=DRAFT)
    version = models.PositiveIntegerField(default=1)
    completed_step = models.PositiveSmallIntegerField(default=0)
    title = models.CharField(max_length=100, blank=True)
    slug = models.CharField(max_length=90, blank=True)
    description = models.TextField(max_length=3000, blank=True)
    norm_text = models.TextField(blank=True)
    district = models.ForeignKey(District, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    species = models.ForeignKey(Species, on_delete=models.PROTECT, related_name="+")
    breed = models.ForeignKey(Breed, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    purpose = models.CharField(max_length=10, choices=PURPOSES)
    sex = models.CharField(max_length=6, choices=SEXES)
    qty = models.PositiveIntegerField()
    age_min_days = models.PositiveIntegerField()
    age_max_days = models.PositiveIntegerField()
    attrs = models.JSONField(default=dict, blank=True)
    split = models.BooleanField(default=False)
    price_mode = models.CharField(max_length=5, choices=[("unit", "Adet fiyatı"), ("total", "Toplam fiyat")], default="unit")
    amount_kurus = models.BigIntegerField(null=True, blank=True)
    radius_km = models.PositiveSmallIntegerField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    first_published_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    rules_version = models.CharField(max_length=20, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    review_flags = models.JSONField(default=list, blank=True)
    reject_reason = models.CharField(max_length=500, blank=True)
    reject_field = models.CharField(max_length=20, blank=True)
    is_demo = models.BooleanField(default=False)

    class Meta:
        indexes = [
            models.Index(fields=["status", "kind", "species", "published_at", "id"], name="listing_search_idx"),
            models.Index(fields=["district", "status"], name="listing_district_idx"),
            models.Index(fields=["status", "expires_at"], name="listing_expiry_idx"),
            models.Index(fields=["owner", "updated_at"], name="listing_owner_idx"),
            GinIndex(fields=["norm_text"], name="listing_norm_trgm", opclasses=["gin_trgm_ops"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=[SALE, WANT]), name="listing_kind_valid"),
            models.CheckConstraint(condition=Q(status__in=list(STATUS_LABELS)), name="listing_status_valid"),
            models.CheckConstraint(
                condition=~Q(status=ACTIVE)
                | Q(
                    qty__gt=0,
                    amount_kurus__gt=0,
                    age_min_days__lte=models.F("age_max_days"),
                    published_at__isnull=False,
                    expires_at__isnull=False,
                    district__isnull=False,
                ),
                name="listing_active_complete",
            ),
            models.CheckConstraint(condition=Q(radius_km__isnull=True) | Q(radius_km__in=RADII), name="listing_radius_valid"),
        ]

    def __str__(self):
        return self.title or f"Taslak {self.pk}"

    # --- durum -----------------------------------------------------------
    def effective_status(self, now=None):
        """Süresi geçmiş aktif kayıt, worker çalışmasa da expired sayılır."""
        if self.status == ACTIVE and self.expires_at and self.expires_at <= (now or timezone.now()):
            return EXPIRED
        return self.status

    @property
    def status_label(self):
        return STATUS_LABELS[self.effective_status()]

    @property
    def is_public(self):
        return self.effective_status() == ACTIVE and self.owner.status == "active" and self.species.enabled

    @property
    def is_sale(self):
        return self.kind == SALE

    # --- para --------------------------------------------------------------
    @property
    def unit_fraction(self):
        if not self.amount_kurus or not self.qty:
            return None
        return Fraction(self.amount_kurus, self.qty) if self.price_mode == "total" else Fraction(self.amount_kurus)

    @property
    def total_kurus(self):
        if not self.amount_kurus or not self.qty:
            return None
        return self.amount_kurus if self.price_mode == "total" else self.amount_kurus * self.qty

    @property
    def unit_label(self):
        return self.species.unit

    @property
    def is_mammal(self):
        return self.species.group == MAMMAL

    def get_absolute_url(self):
        base = "ilan" if self.kind == SALE else "talep"
        return f"/{base}/{self.pk}/{self.slug or 'ilan'}/"

    @property
    def price_summary(self):
        from .selectors import price_view

        view = price_view(self)
        return view["summary"] if view else ""

    @property
    def reject_step(self):
        from .rules import STEP_OF_FIELD

        return STEP_OF_FIELD.get(self.reject_field, 1)

    @property
    def edit_url(self):
        return f"/hesabim/ilanlar/{self.pk}/duzenle/"


class Media(BaseModel):
    IMAGE, VIDEO = "image", "video"
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="media")
    kind = models.CharField(max_length=5, choices=[(IMAGE, "Fotoğraf"), (VIDEO, "Video")])
    position = models.PositiveSmallIntegerField()
    private_key = models.CharField(max_length=80)
    preview_key = models.CharField(max_length=80, blank=True)
    source_key = models.CharField(max_length=80, blank=True)
    state = models.CharField(max_length=6, choices=[("queued", "Sırada"), ("ready", "Hazır"), ("failed", "Başarısız")], default="queued")
    error_code = models.CharField(max_length=40, blank=True)
    bytes = models.PositiveBigIntegerField(default=0)
    duration_ms = models.PositiveIntegerField(null=True, blank=True)
    alt = models.CharField(max_length=160, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["listing", "position"], name="media_unique_position", deferrable=models.Deferrable.DEFERRED),
        ]

    def url(self, variant):
        return f"/medya/{self.pk}/{variant}/"

    @property
    def thumb_url(self):
        return self.url("480" if self.kind == self.IMAGE else "poster")

    @property
    def card_url(self):
        return self.url("960" if self.kind == self.IMAGE else "poster")

    @property
    def full_url(self):
        return self.url("1600" if self.kind == self.IMAGE else "video")


class Favorite(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="favorites")
    listing = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="favorites")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "listing"], name="favorite_unique")]


class Match(BaseModel):
    want = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="matches_as_want")
    sale = models.ForeignKey(Listing, on_delete=models.CASCADE, related_name="matches_as_sale")
    want_version = models.PositiveIntegerField()
    sale_version = models.PositiveIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["want", "sale"], name="match_unique_pair")]
