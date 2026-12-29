"""Tekrarlanabilir deneme verisi. Aynı anahtarlarla günceller ya da oluşturur."""

import secrets
import shutil
import subprocess
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django_otp.plugins.otp_totp.models import TOTPDevice
from PIL import Image, ImageDraw, ImageFont

from apps.accounts.models import User
from apps.catalog.models import Breed, District, Province, Species
from apps.catalog.selectors import clear_cache
from apps.core.text import normalize_tr, slugify_tr

from . import matching
from . import media as store
from .models import ACTIVE, EXPIRED, PENDING, SALE, SOLD, WANT, Listing, Media

NS = uuid.UUID("6f1d3c2a-5b7e-4c1d-9a0f-3e2b1c4d5e6f")
SOURCE = "demo-yaklasik"
USERS = [
    ("alici", "Ayşe Alıcı", "", "member"),
    ("satici", "Selim Satıcı", "Satıcı Çiftliği (demo)", "member"),
    ("komsu", "Kemal Komşu", "", "member"),
    ("denetci", "Deniz Denetçi", "", "mod"),
    ("yonetici", "Yeter Yönetici", "", "admin"),
]
DISTRICTS = {
    "polatli": ("06", "Polatlı", 39.58, 32.15),
    "haymana": ("06", "Haymana", 39.43, 32.50),
    "cihanbeyli": ("42", "Cihanbeyli", 38.66, 32.92),
    "kirikkale": ("71", "Merkez", 39.85, 33.51),
    "kirsehir": ("40", "Merkez", 39.15, 34.16),
    "yozgat": ("66", "Merkez", 39.82, 34.81),
}
TL = 100
# kod, sahip, ilçe, tür, ırk, amaç, cinsiyet, adet, yaş aralığı, bölünebilir, fiyat türü, tutar (TL), durum, gün önce, başlık
SALES = [
    ("S1", "satici", "polatli", "sheep", "merinos", "breeding", "female", 12, (365, 450), False, "total", 288000, ACTIVE, 2, "Polatlı’da 12 baş damızlık Merinos"),
    ("S2", "komsu", "haymana", "sheep", "merinos", "breeding", "female", 20, (370, 420), True, "unit", 25001, ACTIVE, 3, "Haymana’da 20 baş damızlık Merinos koyun"),
    ("S3", "satici", "kirsehir", "cattle", "simental", "breeding", "female", 2, (730, 900), False, "total", 155, PENDING, 0, "Kırşehir’de 2 baş damızlık Simental düve"),
    ("S4", "komsu", "cihanbeyli", "chicken", "ataks", "egg", "female", 80, (150, 180), True, "unit", 350, ACTIVE, 1, "Cihanbeyli’de 80 adet Ataks yumurta tavuğu"),
    ("S5", "satici", "yozgat", "goat", "kil", "milk", "female", 6, (540, 900), True, "unit", 14000, SOLD, 12, "Yozgat’ta 6 baş süt amaçlı Kıl keçisi"),
    ("S6", "komsu", "kirikkale", "goose", "diger", "meat", "mixed", 3, (240, 300), True, "unit", 2000, EXPIRED, 35, "Kırıkkale’de 3 adet besili kaz"),
]
COMPARABLES = [20000, 22000, 24000, 26000, 28000]
FILLERS = [
    ("cattle", "holstayn", "milk", "female", 4, (900, 1400), True, 165000, "cihanbeyli", "Cihanbeyli’de 4 baş Holştayn süt ineği"),
    ("cattle", "montofon", "breeding", "female", 3, (500, 700), False, 140000, "kirsehir", "Kırşehir’de 3 baş Montofon düve"),
    ("cattle", "yerli-kara", "meat", "male", 5, (400, 520), True, 98000, "yozgat", "Yozgat’ta 5 baş besilik Yerli Kara tosun"),
    ("cattle", "simental", "meat", "male", 8, (450, 600), True, 125000, "polatli", "Polatlı’da 8 baş Simental besi danası"),
    ("goat", "saanen", "milk", "female", 10, (400, 800), True, 16500, "kirikkale", "Kırıkkale’de 10 baş Saanen süt keçisi"),
    ("goat", "ankara", "breeding", "mixed", 15, (300, 700), False, 12000, "haymana", "Haymana’da 15 baş Ankara keçisi"),
    ("goat", "kil", "meat", "male", 7, (200, 300), True, 9500, "cihanbeyli", "Cihanbeyli’de 7 baş Kıl keçisi oğlak"),
    ("sheep", "akkaraman", "meat", "male", 25, (180, 240), True, 13500, "cihanbeyli", "Cihanbeyli’de 25 baş Akkaraman kuzu"),
    ("sheep", "kivircik", "breeding", "female", 9, (400, 600), False, 21000, "kirsehir", "Kırşehir’de 9 baş Kıvırcık koyun"),
    ("chicken", "lohman", "egg", "female", 120, (140, 160), True, 320, "polatli", "Polatlı’da 120 adet Lohman yarka"),
    ("chicken", "sussex", "breeding", "mixed", 30, (200, 260), True, 450, "yozgat", "Yozgat’ta 30 adet Sussex damızlık"),
    ("turkey", "diger", "meat", "mixed", 20, (150, 200), True, 2400, "kirikkale", "Kırıkkale’de 20 adet besili hindi"),
    ("turkey", "melez", "breeding", "female", 6, (300, 400), False, 2800, "haymana", "Haymana’da 6 adet damızlık hindi"),
    ("goose", "diger", "meat", "mixed", 12, (200, 260), True, 2100, "kirsehir", "Kırşehir’de 12 adet köy kazı"),
    ("duck", "diger", "egg", "female", 18, (180, 240), True, 650, "polatli", "Polatlı’da 18 adet yumurtacı ördek"),
    ("duck", "melez", "meat", "mixed", 25, (90, 120), True, 480, "cihanbeyli", "Cihanbeyli’de 25 adet besilik ördek"),
    ("quail", "diger", "egg", "female", 200, (60, 90), True, 85, "yozgat", "Yozgat’ta 200 adet yumurtacı bıldırcın"),
]
# Açık lisanslı örnek fotoğraflar, kaynaklar NOTICE.md'de. Fotoğrafı olmayan türde sade bir yer tutucu çizilir.
PHOTO_DIR = Path(__file__).resolve().parent / "demo_photos"
PHOTOS = {"cattle": "sigir", "sheep": "koyun", "goat": "keci", "chicken": "tavuk"}
_DRAWINGS = Path(tempfile.gettempdir()) / "haypar-demo-gorsel"
_VIDEO = _DRAWINGS / "video"


def demo_id(*parts):
    return uuid.uuid5(NS, ":".join(str(p) for p in parts))


def allowed():
    return settings.APP_ENV in ("local", "test") and (settings.DEMO_ENABLED or settings.APP_ENV == "test")


def draw(species, variant):
    """Türün örnek fotoğrafı. Fotoğraf yoksa tür adını yazan sade görsel."""
    files = sorted(PHOTO_DIR.glob(f"{PHOTOS[species]}-*.jpg")) if species in PHOTOS else []
    if files:
        with Image.open(files[variant % len(files)]) as photo:
            return photo.convert("RGB")
    img = Image.new("RGB", (1600, 1200), (232, 239, 233))
    label = Species.objects.get(slug=species).title
    ImageDraw.Draw(img).text((800, 600), f"{label}, örnek ilan", fill=(63, 102, 82), font=ImageFont.load_default(size=150), anchor="mm")
    return img


def _ensure_image(listing, index):
    media_id = demo_id("media", listing.pk, index)
    media = Media.objects.filter(pk=media_id).first()
    if media and media.state == "ready" and store.variant_path(media, "480").exists():
        return
    key = media.private_key if media else store.new_key()
    variant = (index + listing.pk.int) % 4
    cached = _DRAWINGS / f"{listing.species.slug}-{variant}"
    if not (cached / "480.jpg").exists():  # aynı görsel süreç boyunca bir kez üretilir
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "cizim.png"
            draw(listing.species.slug, variant).save(source, "PNG")
            store.process_image(source, cached)
    target = store.store_dir(key)
    shutil.copytree(cached, target, dirs_exist_ok=True)
    size = sum(f.stat().st_size for f in target.iterdir())
    Media.objects.update_or_create(
        pk=media_id,
        defaults={"listing": listing, "kind": "image", "position": index, "private_key": key, "state": "ready", "bytes": size, "alt": f"{listing.species.title} örnek görseli"},
    )


def _ensure_video(listing, position):
    media_id = demo_id("video", listing.pk)
    media = Media.objects.filter(pk=media_id).first()
    if media and media.state == "ready" and store.variant_path(media, "video").exists():
        return
    key = media.private_key if media else store.new_key()
    if not (_VIDEO / "video.mp4").exists():
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "test.mp4"
            subprocess.run(  # noqa: S603 - sabit argümanlar
                [settings.FFMPEG_BIN, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24", "-t", "4", "-an", "-pix_fmt", "yuv420p", str(source)],
                check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
            )  # fmt: skip
            store.process_video(source, _VIDEO)
    target = store.store_dir(key)
    shutil.copytree(_VIDEO, target, dirs_exist_ok=True)
    size, duration = sum(f.stat().st_size for f in target.iterdir()), 4000
    Media.objects.update_or_create(
        pk=media_id,
        defaults={"listing": listing, "kind": "video", "position": position, "private_key": key, "preview_key": key, "state": "ready", "bytes": size, "duration_ms": duration, "alt": "Kısa sessiz test videosu"},
    )


def _description(title, kind):
    if kind == WANT:
        return f"{title}. Bu bir demo alım talebidir. Uygun ilanı olan satıcılar site içinden teklif gönderebilir. Gerçek bir alım isteği değildir."
    return f"{title}. Bu bir demo ilanıdır, gerçek satış değildir. Hayvanlar ilçe merkezine yakın işletmede görülebilir. Bilgiler satıcı beyanıdır."


class Seeder:
    def __init__(self, out=print):
        self.out = out
        self.now = timezone.now()
        self.users = {}
        self.districts = {}
        self.species = {s.slug: s for s in Species.objects.all()}
        self.breeds = {(b.species.slug, b.slug): b for b in Breed.objects.select_related("species")}
        self.passwords = {}
        self.secrets = {}

    def run(self, reset_passwords=False):
        self._users(reset_passwords)
        self._districts()
        with transaction.atomic():
            for row in SALES:
                self._sale(*row)
            for index, price in enumerate(COMPARABLES):
                self._sale(f"C{index + 1}", "komsu", "haymana" if index % 2 else "polatli", "sheep", "merinos", "breeding", "female", 30, (400, 600), False, "unit", price, ACTIVE, 4 + index, f"30 baş toplu damızlık Merinos sürüsü ({index + 1})")
            for index, (species, breed, purpose, sex, qty, ages, split, price, district, title) in enumerate(FILLERS):
                owner = "satici" if index % 2 else "komsu"
                self._sale(f"F{index + 1}", owner, district, species, breed, purpose, sex, qty, ages, split, "unit", price, ACTIVE, 5 + index, title)
            self._want("T1", "alici", "polatli", "sheep", "merinos", "breeding", "female", 12, (300, 500), 50, 25000, "Polatlı çevresinde 12 baş damızlık Merinos arıyorum")
            self._want("T2", "komsu", "kirikkale", "cattle", None, "milk", "female", 3, (700, 1800), 250, 180000, "Kırıkkale çevresinde 3 baş süt ineği arıyorum")
        clear_cache()
        for code in ("T1", "T2"):
            matching.recompute(demo_id("listing", code))
        return self

    def _users(self, reset_passwords):
        for name, display, farm, role in USERS:
            pk = demo_id("user", name)
            user = User.objects.filter(pk=pk).first()
            created = user is None
            if created:
                user = User(pk=pk, email=f"{name}@example.test")
            user.display_name, user.farm_name, user.role = display, farm, role
            user.status, user.is_demo, user.closed_at = "active", True, None
            user.verified_at = user.verified_at or self.now
            if created or reset_passwords or not user.has_usable_password():
                password = secrets.token_urlsafe(9)
                user.set_password(password)
                self.passwords[name] = password
            user.save()
            if role in ("mod", "admin"):
                device = TOTPDevice.objects.filter(user=user, confirmed=True).first()
                if device is None or reset_passwords:
                    TOTPDevice.objects.filter(user=user).delete()
                    device = TOTPDevice.objects.create(user=user, name="Demo", confirmed=True)
                    import base64

                    self.secrets[name] = base64.b32encode(device.bin_key).decode()
            self.users[name] = user

    def _districts(self):
        for key, (code, name, lat, lon) in DISTRICTS.items():
            province = Province.objects.get(code=code)
            district, _ = District.objects.update_or_create(province=province, name=name, defaults={"lat": lat, "lon": lon, "source_version": SOURCE})
            self.districts[key] = district

    def _base(self, code, owner, district, species, breed, purpose, sex, qty, ages, title, kind):
        district_obj = self.districts[district]
        species_obj = self.species[species]
        breed_obj = self.breeds[(species, breed)] if breed else None
        return {
            "owner": self.users[owner], "kind": kind, "title": title, "slug": slugify_tr(title), "description": _description(title, kind),
            "district": district_obj, "species": species_obj, "breed": breed_obj, "purpose": purpose, "sex": sex, "qty": qty,
            "age_min_days": ages[0], "age_max_days": ages[1], "completed_step": 4, "is_demo": True, "attrs": {},
            "rules_version": settings.RULES_VERSION, "accepted_at": self.now, "reject_reason": "", "reject_field": "",
            "norm_text": normalize_tr(" ".join([title, species_obj.title, breed_obj.title if breed_obj else "", district_obj.name, district_obj.province.name])),
        }  # fmt: skip

    def _publish(self, fields, status, days_ago):
        published = self.now - timedelta(days=days_ago, hours=1)
        fields.update({"status": status, "published_at": None, "first_published_at": None, "expires_at": None, "closed_at": None, "review_flags": []})
        if status == PENDING:
            return
        fields.update({"published_at": published, "first_published_at": published, "expires_at": published + timedelta(days=settings.LISTING_TTL_DAYS)})
        if status in (SOLD, EXPIRED):
            fields["closed_at"] = self.now - timedelta(days=1) if status == SOLD else fields["expires_at"]

    def _sale(self, code, owner, district, species, breed, purpose, sex, qty, ages, split, mode, price_tl, status, days_ago, title):
        fields = self._base(code, owner, district, species, breed, purpose, sex, qty, ages, title, SALE)
        fields.update({"split": split, "price_mode": mode, "amount_kurus": price_tl * TL, "radius_km": None})
        self._publish(fields, status, days_ago)
        if code == "S3":
            fields["review_flags"] = ["price_low"]
        listing, created = Listing.objects.update_or_create(pk=demo_id("listing", code), defaults=fields)
        if not created:
            Listing.objects.filter(pk=listing.pk).update(version=listing.version + 1)
        _ensure_image(listing, 0)
        if code in ("S1", "S2"):
            _ensure_image(listing, 1)
        if code == "S4":
            _ensure_video(listing, 1)
        return listing

    def _want(self, code, owner, district, species, breed, purpose, sex, qty, ages, radius, cap_tl, title):
        fields = self._base(code, owner, district, species, breed, purpose, sex, qty, ages, title, WANT)
        fields.update({"split": False, "price_mode": "unit", "amount_kurus": cap_tl * TL, "radius_km": radius})
        self._publish(fields, ACTIVE, 1)
        listing, _ = Listing.objects.update_or_create(pk=demo_id("listing", code), defaults=fields)
        return listing


def reset_demo_users():
    """Demo sıfırlama yalnız demo kullanıcılarının kayıtlarını siler."""
    owners = User.objects.filter(pk__in=[demo_id("user", name) for name, *_ in USERS])
    for listing in Listing.objects.filter(owner__in=owners):
        store.delete_listing_files(listing)
    Listing.objects.filter(owner__in=owners).delete()
    from apps.messaging.models import Block, Notification, Thread

    Thread.objects.filter(owner__in=owners).delete()
    Thread.objects.filter(initiator__in=owners).delete()
    Notification.objects.filter(user__in=owners).delete()
    Block.objects.filter(blocker__in=owners).delete()
