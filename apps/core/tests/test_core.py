import os
import subprocess
import sys
from fractions import Fraction

from django.conf import settings
from django.test import Client, SimpleTestCase, TestCase

from apps.core import ratelimit
from apps.core.errors import RateLimited
from apps.core.money import MoneyError, format_fraction, format_kurus, median, parse_tl, words_tl
from apps.core.text import clean_block, contact_flags, has_html, locative, normalize_tr
from tests.base import get_json


class MoneyTests(SimpleTestCase):
    def test_gecerli_girdiler(self):
        cases = {"288.000,00": 28800000, "288000": 28800000, "1.234.567,8": 123456780, "0,50": 50, "33,33": 3333, " 250 TL ": 25000}
        for text, expected in cases.items():
            self.assertEqual(parse_tl(text), expected, text)

    def test_belirsiz_ve_gecersiz_girdiler_reddedilir(self):
        for text in ["", "0", "0,00", "-5", "1e5", "288.00", "1.5", "288000.50", "1,234", "0100", "1.000.00", "12,345", "bin", "1 000", "100000000001"]:
            with self.assertRaises(MoneyError, msg=text):
                parse_tl(text)

    def test_gosterim_yarim_yukari_yuvarlar(self):
        self.assertEqual(format_kurus(28800000), "288.000 TL")
        self.assertEqual(format_fraction(Fraction(10000, 3)), "≈33,33 TL")
        self.assertEqual(format_fraction(Fraction(5, 2)), "≈0,03 TL")  # 2,5 kuruş yukarı yuvarlanır
        self.assertEqual(format_fraction(Fraction(2400000)), "24.000 TL")

    def test_ortanca(self):
        self.assertEqual(median([Fraction(1), Fraction(3), Fraction(2)]), 2)
        self.assertEqual(median([Fraction(1), Fraction(2), Fraction(3), Fraction(4)]), Fraction(5, 2))
        self.assertIsNone(median([]))

    def test_yaziyla(self):
        self.assertEqual(words_tl(28800000), "iki yüz seksen sekiz bin Türk lirası")
        self.assertEqual(words_tl(100150), "bin bir Türk lirası elli kuruş")
        self.assertEqual(words_tl(210000000), "iki milyon yüz bin Türk lirası")


class TextTests(SimpleTestCase):
    def test_turkce_normalizasyon(self):
        self.assertEqual(normalize_tr("IŞIK İĞDE Çubuk"), "isik igde cubuk")
        self.assertEqual(normalize_tr("Kıvırcık"), normalize_tr("KIVIRCIK"))
        self.assertEqual(normalize_tr("İstanbul"), normalize_tr("istanbul"))

    def test_iletisim_isaretleri(self):
        self.assertEqual(contact_flags("Arayın 0532 123 45 67"), ["phone"])
        self.assertIn("email", contact_flags("yaz: ali@ornek.com"))
        self.assertIn("link", contact_flags("www.ornek.com adresine bak"))
        self.assertIn("payment", contact_flags("Önce kapora alırım"))
        self.assertEqual(contact_flags("12 baş koyun, 365 ile 450 günlük, 2024 doğumlu, 24.000 TL"), [])

    def test_html_ve_bosluk(self):
        self.assertTrue(has_html("<b>kalın</b>"))
        self.assertTrue(has_html("&lt;script&gt;"))
        self.assertFalse(has_html("3 < 5 ve 7 > 2"))
        self.assertEqual(clean_block("  a   b \r\n\r\n\r\n c  "), "a b\n\nc")

    def test_bulunma_eki(self):
        self.assertEqual([locative(n) for n in ("Polatlı", "Merkez", "Çubuk", "Haymana", "Cihanbeyli")], ["Polatlı’da", "Merkez’de", "Çubuk’ta", "Haymana’da", "Cihanbeyli’de"])


class RateLimitTests(TestCase):
    def test_sinir_asilinca_retry_after(self):
        limit, window = settings.RATE_LIMITS["verify_mail"]
        for _ in range(limit):
            ratelimit.hit("verify_mail", "konu")
        with self.assertRaises(RateLimited) as caught:
            ratelimit.hit("verify_mail", "konu")
        self.assertTrue(0 < caught.exception.retry_after <= window)
        ratelimit.hit("verify_mail", "baska-konu")  # sayaç konuya özeldir

    def test_istemci_ip_basligina_yalniz_yetkili_proxyde_guvenilir(self):
        class Request:
            META = {"REMOTE_ADDR": "203.0.113.9", "HTTP_X_FORWARDED_FOR": "198.51.100.7"}

        self.assertEqual(ratelimit.client_ip(Request), "203.0.113.9")
        with self.settings(TRUSTED_PROXIES=["203.0.113.0/24"]):
            self.assertEqual(ratelimit.client_ip(Request), "198.51.100.7")


class HttpTests(TestCase):
    def test_guvenlik_basliklari(self):
        response = Client().get("/")
        self.assertIn("default-src 'self'", response["Content-Security-Policy"])
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertEqual(response["X-Robots-Tag"], "noindex, nofollow")  # test ortamı dizine kapalı
        self.assertTrue(response["X-Request-ID"])
        self.assertNotIn("style=", response.content.decode())  # CSP satır içi stile izin vermez

    def test_json_hata_bicimi(self):
        response = get_json(Client(), "/ilan/00000000-0000-0000-0000-000000000000/x/")
        self.assertEqual(response.status_code, 404)
        error = response.json()["error"]
        self.assertEqual(error["code"], "not_found")
        self.assertEqual(error["request_id"], response["X-Request-ID"])
        self.assertEqual(get_json(Client(), "/olmayan-sayfa/").json()["error"]["code"], "not_found")

    def test_csrf_korumasi(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post("/giris/", {"email": "a@example.test", "password": "x"}).status_code, 403)

    def test_saglik_uclari(self):
        from apps.insights.services import beat

        client = Client()
        self.assertEqual(client.get("/health/live").status_code, 200)
        self.assertEqual(client.get("/health/ready").status_code, 503)  # worker kalp atışı yok
        beat()
        response = client.get("/health/ready")
        self.assertEqual((response.status_code, response.content), (200, b"ready"))

    def test_robots_test_ortaminda_kapali(self):
        self.assertIn("Disallow: /\n", Client().get("/robots.txt").content.decode())

    def test_sabit_sayfalar(self):
        for path in ("/guvenlik/", "/kosullar/", "/cerezler/", "/kurallar/", "/gizlilik/", "/iletisim/"):
            response = Client().get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertNotContains(response, "A.Ş.")
        self.assertContains(Client().get("/iletisim/"), "Deneme ortamı")


class ProductionGuardTests(SimpleTestCase):
    def _run(self, **env):
        base = {"PATH": os.environ["PATH"], "APP_ENV": "production", "DATABASE_URL": "postgresql://u:p@db.internal/haypar"}
        base.update(env)
        return subprocess.run([sys.executable, "-c", "import django; django.setup()"], env={**base, "DJANGO_SETTINGS_MODULE": "config.settings"}, capture_output=True, text=True, cwd=settings.BASE_DIR)

    def test_eksik_sir_demo_debug_ve_ornek_alan_adi_durdurur(self):
        good = {
            "SECRET_KEY": "k" * 60, "ALLOWED_HOSTS": "pazar.gercek-alan.tr", "PUBLIC_ORIGIN": "https://pazar.gercek-alan.tr", "SMTP_HOST": "smtp.gercek-alan.tr",
            "FROM_EMAIL": "bilgi@gercek-alan.tr", "SUPPORT_EMAIL": "destek@gercek-alan.tr", "OPERATOR_NAME": "Deneme", "HOSTING_PROVIDER": "Deneme", "MAIL_PROVIDER": "Deneme", "TRANSFER_NOTE": "Deneme", "MEDIA_ROOT": "/tmp/haypar-prod-media-test", "DEBUG": "0", "DEMO_ENABLED": "0", "STATIC_ROOT": "/tmp/haypar-prod-static-test",
        }  # fmt: skip
        self.assertEqual(self._run(**good).returncode, 0)
        for change in ({"SECRET_KEY": ""}, {"DEMO_ENABLED": "1"}, {"DEBUG": "1"}, {"ALLOWED_HOSTS": "example.com"}, {"PUBLIC_ORIGIN": "http://pazar.gercek-alan.tr"}, {"SMTP_HOST": ""}, {"OPERATOR_NAME": ""}, {"TRANSFER_NOTE": ""}, {"SUPPORT_EMAIL": "destek@example.com"}):
            result = self._run(**{**good, **change})
            self.assertNotEqual(result.returncode, 0, change)
            self.assertIn("Canlı ortam başlatılamaz", result.stderr)
