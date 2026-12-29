"""Testler için ortak yardımcılar. Her test izole veriden başlar."""

import io
import json
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from django_otp.plugins.otp_totp.models import TOTPDevice
from PIL import Image

from apps.accounts.models import User
from apps.catalog.selectors import clear_cache
from apps.insights import services as jobs
from apps.listings import demo
from apps.listings.models import Listing

JSON = {"HTTP_ACCEPT": "application/json"}
PASSWORD = "Deneme-Parola-42"


def make_user(name, role="member", verified=True):
    user = User.objects.create_user(f"{name}@example.test", PASSWORD, display_name=name.title(), role=role)
    if verified:
        user.verified_at = timezone.now()
        user.save()
    return user


def client_for(user, otp=None):
    """Giriş yapmış istemci. Yetkililer için ikinci adım da doğrulanmış sayılır."""
    client = Client()
    client.force_login(user)
    if otp if otp is not None else user.role in ("mod", "admin"):
        device = TOTPDevice.objects.filter(user=user, confirmed=True).first() or TOTPDevice.objects.create(user=user, name="test", confirmed=True)
        session = client.session
        session["otp_device_id"] = device.persistent_id
        session.save()
    return client


def post_json(client, url, data=None):
    return client.post(url, json.dumps(data or {}), content_type="application/json", **JSON)


def get_json(client, url, data=None):
    return client.get(url, data or {}, **JSON)


def image_bytes(size=(900, 700), color=(120, 160, 90), fmt="JPEG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, fmt)
    return buffer.getvalue()


def image_file(name="foto.jpg", **kwargs):
    return SimpleUploadedFile(name, image_bytes(**kwargs), content_type="image/jpeg")


def video_bytes(seconds):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "v.mp4"
        subprocess.run(
            [settings.FFMPEG_BIN, "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=5", "-t", str(seconds), "-an", "-pix_fmt", "yuv420p", str(path)],
            check=True, capture_output=True, timeout=120,
        )  # fmt: skip
        return path.read_bytes()


class MediaMixin:
    """Her test sınıfı kendi geçici medya dizinini kullanır."""

    @classmethod
    def setUpClass(cls):
        cls._media = tempfile.mkdtemp(prefix="haypar-test-media-")
        cls._override = override_settings(MEDIA_ROOT=Path(cls._media))
        cls._override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._override.disable()
        shutil.rmtree(cls._media, ignore_errors=True)

    def setUp(self):
        super().setUp()
        clear_cache()


class DemoMixin(MediaMixin):
    """30-Demo verisini yükler ve kodla erişim sağlar."""

    def seed(self):
        self.seeder = demo.Seeder().run()
        self.users = self.seeder.users
        for user in self.users.values():
            user.set_password(PASSWORD)
            user.save()
        return self.seeder

    def listing(self, code):
        return Listing.objects.select_related("owner", "species", "breed", "district__province").get(pk=demo.demo_id("listing", code))

    def district(self, key):
        return self.seeder.districts[key]


class DemoTestCase(DemoMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.seed()


class DemoTransactionTestCase(DemoMixin, TransactionTestCase):
    def setUp(self):
        super().setUp()
        from apps.catalog import seed
        from apps.catalog.models import Breed, District, Province, Species

        seed.apply(Province, Species, Breed)  # TransactionTestCase tabloları boşaltır
        seed.apply_districts(Province, District)
        clear_cache()
        self.seed()


def run_jobs():
    return jobs.run_due()


def new_uuid():
    return str(uuid.uuid4())


def animal_step(**overrides):
    data = {"species": "sheep", "breed": "merinos", "purpose": "breeding", "sex": "female", "qty": "12", "age_min": "365", "age_max": "450", "age_unit": "day"}
    data.update(overrides)
    return data
