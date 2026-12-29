"""Gerçek tarayıcı testleri için ortak altyapı.

Tarayıcı E2E_BROWSER ile seçilir (chromium ya da webkit). Playwright'ın indirdiği
sürüm yoksa E2E_CHROMIUM_PATH ile kurulu bir Chromium gösterilebilir.
Başarısız testte ekran görüntüsü var/e2e-hatalar/ altına yazılır.
"""

import glob
import os
import re
from pathlib import Path

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")  # eşzamanlı Playwright kendi döngüsünü çalıştırır

from django.conf import settings  # noqa: E402
from django.contrib.staticfiles.testing import StaticLiveServerTestCase  # noqa: E402
from django.core import mail  # noqa: E402
from django_otp.oath import totp  # noqa: E402
from django_otp.plugins.otp_totp.models import TOTPDevice  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402

from apps.catalog import seed  # noqa: E402
from apps.catalog.models import Breed, District, Province, Species  # noqa: E402
from apps.catalog.selectors import clear_cache  # noqa: E402
from tests.base import PASSWORD, DemoMixin  # noqa: E402

BROWSER = os.environ.get("E2E_BROWSER", "chromium")
FAIL_DIR = Path(settings.BASE_DIR) / "var" / "e2e-hatalar"
SIZES = {"320": (320, 640), "390": (390, 844), "768": (768, 1024), "1440": (1440, 900)}

expect.set_options(timeout=15000)


def _chromium_path():
    explicit = os.environ.get("E2E_CHROMIUM_PATH")
    if explicit:
        return explicit
    root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
    found = sorted(glob.glob(os.path.join(root, "chromium-*", "chrome-linux*", "chrome"))) if root else []
    return found[-1] if found else None


class BrowserCase(DemoMixin, StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pw = sync_playwright().start()
        options = {"headless": True}
        if BROWSER == "chromium":
            options["args"] = ["--no-sandbox"]
        try:
            cls.browser = getattr(cls.pw, BROWSER).launch(**options)
        except Exception:
            path = _chromium_path() if BROWSER == "chromium" else None
            if not path:
                cls.pw.stop()
                super().tearDownClass()
                raise
            cls.browser = cls.pw.chromium.launch(executable_path=path, **options)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        seed.apply(Province, Species, Breed)  # canlı sunucu testleri tabloları boşaltır
        seed.apply_districts(Province, District)
        clear_cache()
        self.seed()
        mail.outbox = []
        self.contexts = []
        self.pages = []

    def tearDown(self):
        failed = any(test is self for test, _ in self._outcome.result.failures + self._outcome.result.errors)
        if failed:
            FAIL_DIR.mkdir(parents=True, exist_ok=True)
            for index, page in enumerate(self.pages):
                try:
                    page.screenshot(path=str(FAIL_DIR / f"{BROWSER}-{self.id().split('.')[-1]}-{index}.png"), full_page=True)
                except Exception:  # noqa: BLE001 - kapanmış sayfa görüntülenemez
                    pass
        for context in self.contexts:
            context.close()
        super().tearDown()

    # --- yardımcılar ---------------------------------------------------------

    def url(self, path):
        return self.live_server_url + path

    def open(self, size="1440", **options):
        width, height = SIZES[size]
        context = self.browser.new_context(viewport={"width": width, "height": height}, locale="tr-TR", **options)
        context.set_default_timeout(15000)
        page = context.new_page()
        self.contexts.append(context)
        self.pages.append(page)
        return page

    def login(self, page, user):
        page.goto(self.url("/giris/"))
        page.fill("#id_email", user.email)
        page.fill("#id_password", PASSWORD)
        page.click("main form button")
        page.wait_for_url(re.compile(r"^(?!.*/giris/).*$"))
        if user.role in ("mod", "admin"):
            device = TOTPDevice.objects.get(user=user, confirmed=True)
            page.goto(self.url("/yonetim/"))
            page.fill("#token", f"{totp(device.bin_key, step=device.step, t0=device.t0, digits=device.digits):06d}")
            page.click("main form button")
            page.wait_for_url(re.compile(r"/yonetim/$"))
        return page

    def member(self, user, size="1440", **options):
        return self.login(self.open(size, **options), user)

    def no_overflow(self, page):
        widths = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
        self.assertLessEqual(widths[0], widths[1] + 1, f"yatay taşma {page.url}")
