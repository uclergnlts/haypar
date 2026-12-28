import re
from datetime import timedelta

from django.conf import settings
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from apps.accounts import services
from apps.accounts.models import OneTimeToken, User
from apps.moderation.models import Audit
from tests.base import PASSWORD, DemoTestCase, client_for, get_json, make_user, post_json


class RegistrationTests(TestCase):
    def test_var_olan_adres_ifsa_edilmez(self):
        make_user("eski")
        response = Client().post("/kayit/", {"display_name": "Başkası", "email": "ESKI@example.test", "password": PASSWORD})
        self.assertEqual(response.status_code, 201)  # yeni kayıtla aynı yanıt
        self.assertContains(response, "E-postanı kontrol et", status_code=201)
        self.assertEqual(User.objects.filter(email="eski@example.test").count(), 1)
        self.assertIn("yeni hesap açılmadı", mail.outbox[0].body)

    def test_zayif_parola_ve_html_reddedilir(self):
        response = post_json(Client(), "/kayit/", {"display_name": "<b>Ad</b>", "email": "x@example.test", "password": "12345678"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(set(response.json()["error"]["fields"]), {"display_name", "password"})

    def test_dogrulanmamis_uye_yalniz_profil_ve_dogrulama(self):
        user = make_user("yeni", verified=False)
        client = client_for(user)
        self.assertEqual(client.get("/hesabim/").status_code, 200)
        for path in ("/ilan-ver/", "/mesajlar/", "/favoriler/"):
            response = client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response["Location"].startswith("/hesabim/?dogrulama=1"), path)
        self.assertEqual(get_json(client, "/mesajlar/").json()["error"]["code"], "unverified")
        self.assertEqual(client.post("/hesabim/dogrulama-gonder/").status_code, 303)
        self.assertEqual(len(mail.outbox), 1)

    def test_dogrulama_e_postasi_saatte_uc(self):
        client = client_for(make_user("sabirsiz", verified=False))
        codes = [post_json(client, "/hesabim/dogrulama-gonder/").status_code for _ in range(4)]
        self.assertEqual(codes, [202, 202, 202, 429])

    def test_dogrulama_sonrasi_guvenli_yerel_donus(self):
        client = Client()
        client.post("/kayit/?next=/ilan-ver/", {"display_name": "Dönen", "email": "donen@example.test", "password": PASSWORD, "next": "/ilan-ver/"})
        link = re.search(r"/dogrula/\S+", mail.outbox[0].body).group(0)
        self.assertIn("next=/ilan-ver/", link)
        self.assertEqual(client.post(link.split("?")[0], {"next": "/ilan-ver/"})["Location"], "/ilan-ver/")

    def test_dis_adrese_donus_engellenir(self):
        make_user("donus")
        for target in ("https://kotu.example/", "//kotu.example/", "javascript:alert(1)"):
            response = Client().post("/giris/", {"email": "donus@example.test", "password": PASSWORD, "next": target})
            self.assertEqual(response["Location"], "/", target)

    def test_token_24_saat_sonra_gecersiz(self):
        user = make_user("gec", verified=False)
        raw = services.issue_token(user, "verify")
        OneTimeToken.objects.filter(user=user).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(Client().post(f"/dogrula/{raw}/").status_code, 410)
        user.refresh_from_db()
        self.assertIsNone(user.verified_at)


class LoginTests(TestCase):
    def test_giris_siniri_hesap_basina_on(self):
        make_user("hedef")
        client = Client()
        codes = [client.post("/giris/", {"email": "hedef@example.test", "password": "yanlis-parola"}).status_code for _ in range(11)]
        self.assertEqual(codes, [422] * 10 + [429])
        response = client.post("/giris/", {"email": "hedef@example.test", "password": PASSWORD})
        self.assertEqual(response.status_code, 429)  # doğru parola da sınırı aşamaz
        self.assertTrue(int(response["Retry-After"]) > 0)

    def test_yanit_hesap_varligini_ifsa_etmez(self):
        make_user("var")
        a = post_json(Client(), "/giris/", {"email": "var@example.test", "password": "yanlis-parola"}).json()
        b = post_json(Client(), "/giris/", {"email": "yok@example.test", "password": "yanlis-parola"}).json()
        a["error"].pop("request_id"), b["error"].pop("request_id")
        self.assertEqual(a, b)

    def test_parola_yenileme(self):
        user = make_user("unutkan")
        client = Client()
        for email in ("unutkan@example.test", "olmayan@example.test"):
            self.assertContains(client.post("/sifremi-unuttum/", {"email": email}), "Bu adresle bir hesap varsa")
        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r"/sifre-yenile/[\w-]+/", mail.outbox[0].body).group(0)
        old = client_for(user)
        self.assertEqual(client.post(link, {"password": "kisa"}).status_code, 422)
        self.assertEqual(client.post(link, {"password": "Yepyeni-Parola-77"}).status_code, 303)
        self.assertEqual(client.get(link).status_code, 410)  # tek kullanımlık
        self.assertEqual(old.get("/hesabim/").status_code, 302)  # eski oturum düşer
        self.assertEqual(Client().post("/giris/", {"email": user.email, "password": "Yepyeni-Parola-77"}).status_code, 303)

    def test_parola_yenileme_30_dakika(self):
        user = make_user("yavas")
        raw = services.issue_token(user, "reset")
        token = OneTimeToken.objects.get(user=user)
        self.assertLessEqual(token.expires_at - timezone.now(), timedelta(minutes=30))
        OneTimeToken.objects.filter(pk=token.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(Client().get(f"/sifre-yenile/{raw}/").status_code, 410)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.smtp.EmailBackend", EMAIL_HOST="127.0.0.1", EMAIL_PORT=1, EMAIL_TIMEOUT=1)
    def test_e_posta_kesintisi_gorunur(self):
        response = Client().post("/kayit/", {"display_name": "Postasız", "email": "postasiz@example.test", "password": PASSWORD})
        self.assertContains(response, "gönderilemedi", status_code=201)
        self.assertNotContains(response, "bağlantısı gönderdik", status_code=201)
        self.assertEqual(post_json(Client(), "/sifremi-unuttum/", {"email": "postasiz@example.test"}).status_code, 503)


class AccountTests(DemoTestCase):
    def test_veri_talebi_yalniz_kendi_verisi_ve_parola_ister(self):
        client = client_for(self.users["satici"])
        self.assertEqual(post_json(client, "/hesabim/veri/", {"password": "yanlis"}).status_code, 422)
        data = post_json(client, "/hesabim/veri/", {"password": PASSWORD}).json()["data"]
        self.assertEqual(data["hesap"]["e_posta"], "satici@example.test")
        titles = {row["baslik"] for row in data["ilanlar"]}
        self.assertIn("Polatlı’da 12 baş damızlık Merinos", titles)
        self.assertNotIn("Haymana’da 20 baş damızlık Merinos koyun", titles)
        self.assertNotIn("komsu@example.test", str(data))
        self.assertTrue(Audit.objects.filter(action="user.export", target_id=self.users["satici"].pk).exists())

    def test_profil_guncelleme(self):
        client = client_for(self.users["alici"])
        response = client.post("/hesabim/", {"display_name": "Ayşe A.", "farm_name": "", "bio": "Küçükbaş alıyorum.", "match_opt_in": "on"})
        self.assertEqual(response.status_code, 303)
        user = User.objects.get(pk=self.users["alici"].pk)
        self.assertEqual((user.display_name, user.bio, user.match_opt_in, user.notify_email), ("Ayşe A.", "Küçükbaş alıyorum.", True, False))

    def test_saklama_suresi_dolunca_anonimlestirme(self):
        user = self.users["komsu"]
        services.close_account(user, PASSWORD)
        self.assertEqual(services.purge_closed(), 0)  # süre dolmadı
        User.objects.filter(pk=user.pk).update(closed_at=timezone.now() - timedelta(days=settings.RETENTION_DAYS + 1))
        self.assertEqual(services.purge_closed(), 1)
        user.refresh_from_db()
        self.assertTrue(user.email.endswith("@anon.invalid"))
        self.assertEqual(user.display_name, "Kapatılmış hesap")
        self.assertFalse(user.listings.exists())

    def test_acik_itiraz_varken_anonimlestirme_bekler(self):
        from apps.listings import services as listing_services
        from apps.moderation import services as moderation

        user, s2 = self.users["komsu"], self.listing("S2")
        listing_services.moderate(self.users["denetci"], s2.pk, s2.version, "hide", "Kural ihlali şüphesi")
        moderation.create_appeal(user, s2.pk, "Bu karar hatalı, ilanım kurallara uygun.")
        services.close_account(user, PASSWORD)
        User.objects.filter(pk=user.pk).update(closed_at=timezone.now() - timedelta(days=settings.RETENTION_DAYS + 1))
        self.assertEqual(services.purge_closed(), 0)
