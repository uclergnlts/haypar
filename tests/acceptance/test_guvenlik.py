"""Güvenlik denetimi: yetki matrisi, girdi sınamaları, oturum ve dosya yükleme."""

import io
import os
import re
import subprocess
import sys

from django.core import mail
from django.test import Client, TestCase
from django.urls import get_resolver
from PIL import Image

from apps.accounts.models import User
from apps.listings.models import Listing, Media
from apps.messaging.models import Message, Notification, Thread
from tests.base import PASSWORD, DemoTestCase, client_for, get_json, image_file, make_user, new_uuid, post_json, run_jobs

ZERO = "00000000-0000-0000-0000-000000000000"
PUBLIC_GET = {
    "", "ilanlar/", "talepler/", "kiyasla/", "giris/", "kayit/", "sifremi-unuttum/", "guvenlik/", "kurallar/", "gizlilik/", "kosullar/", "cerezler/", "iletisim/",
    "robots.txt", "sitemap.xml", "manifest.webmanifest", "health/live", "health/ready", "api/ilceler/",
}  # fmt: skip
PAYLOADS = ["'", "' OR '1'='1' --", '"><script>alert(1)</script>', "{{7*7}}", "${7*7}", "../../etc/passwd", "%00", "\x00", "-1", "99999999999999999999", "1e309", "NaN", "[]", "ş" * 5000]


def routes():
    out = []

    def walk(resolver, prefix=""):
        for item in resolver.url_patterns:
            if hasattr(item, "url_patterns"):
                walk(item, prefix + str(item.pattern))
            else:
                out.append(prefix + str(item.pattern))

    walk(get_resolver())
    return out


def fill(route, uid=ZERO):
    route = re.sub(r"<uuid:[^>]+>", uid, route)
    route = re.sub(r"<slug:[^>]+>", "ilanlar", route)
    return "/" + re.sub(r"<str:[^>]+>", "x", route)


class YetkiMatrisi(DemoTestCase):
    def test_girissiz_her_ozel_yol_kapali(self):
        """Giriş yapmamış biri hiçbir özel sayfayı göremez, hiçbir işlemi yapamaz."""
        anon = Client()
        for route in routes():
            url = fill(route)
            public = route in PUBLIC_GET or route.startswith(("ilan/", "talep/", "uretici/", "medya/", "dogrula/", "sifre-yenile/"))
            got = anon.get(url)
            if public:
                self.assertIn(got.status_code, (200, 404, 410, 503), url)
            else:
                self.assertIn(got.status_code, (302, 404, 405), url)
                if got.status_code == 302:
                    self.assertTrue(got["Location"].startswith("/giris/"), url)
            posted = post_json(anon, url, {"version": 1})
            allowed = (400, 401, 403, 404, 405, 422, 429) if not public and route != "cikis/" else (200, 201, 302, 303, 400, 401, 403, 404, 405, 410, 422, 429)
            self.assertIn(posted.status_code, allowed, url)
            self.assertLess(posted.status_code, 500, url)

    def test_uye_yonetim_yollarina_giremez(self):
        member = client_for(self.users["alici"])
        s3 = self.listing("S3")
        for url in ("/yonetim/", "/yonetim/ilanlar/", f"/yonetim/ilan/{s3.pk}/", f"/yonetim/uye/{self.users['komsu'].pk}/", "/yonetim/iki-adim/"):
            self.assertIn(member.get(url).status_code, (403, 404, 405), url)
            self.assertIn(post_json(member, url, {"decision": "approve", "status": "suspended"}).status_code, (403, 404, 405), url)
        self.assertEqual(Listing.objects.get(pk=s3.pk).status, "pending")
        self.assertEqual(User.objects.get(pk=self.users["komsu"].pk).status, "active")

    def test_yetkili_ikinci_adimsiz_islem_yapamaz(self):
        mod = next(u for u in self.users.values() if u.role in ("mod", "admin"))
        client = client_for(mod, otp=False)
        s3 = self.listing("S3")
        self.assertNotEqual(post_json(client, f"/yonetim/ilan/{s3.pk}/", {"decision": "approve"}).status_code, 200)
        self.assertEqual(Listing.objects.get(pk=s3.pk).status, "pending")

    def test_baskasinin_ilanina_hicbir_yoldan_dokunulamaz(self):
        other = client_for(self.users["alici"])
        s3 = self.listing("S3")  # satici'nın incelemedeki ilanı
        before = Listing.objects.get(pk=s3.pk)
        for url in (f"/ilan/{s3.pk}/", f"/ilan/{s3.pk}/{s3.slug}/", f"/hesabim/ilanlar/{s3.pk}/duzenle/", f"/hesabim/ilanlar/{s3.pk}/onay/", f"/hesabim/ilanlar/{s3.pk}/gonderildi/"):
            self.assertEqual(other.get(url).status_code, 404, url)
            self.assertEqual(Client().get(url).status_code in (302, 404), True, url)
        for url, body in (
            (f"/hesabim/ilanlar/{s3.pk}/duzenle/", {"adim": 3, "version": before.version, "title": "Ele geçirildi başlık deneme", "description": "x" * 60}),
            (f"/islem/{s3.pk}/durum/", {"version": before.version, "action": "withdraw"}),
            (f"/islem/{s3.pk}/durum/", {"version": before.version, "action": "sold"}),
            (f"/islem/{s3.pk}/medya-duzenle/", {"version": before.version, "remove_id": new_uuid()}),
        ):
            self.assertEqual(post_json(other, url, body).status_code, 404, url)
        upload = other.post(f"/islem/{s3.pk}/medya/", {"version": before.version, "file": image_file()}, HTTP_ACCEPT="application/json")
        self.assertEqual(upload.status_code, 404)
        after = Listing.objects.get(pk=s3.pk)
        self.assertEqual((after.title, after.status, after.version), (before.title, before.status, before.version))

    def test_yayinda_olmayan_ilanin_medyasi_gizli(self):
        s1, s3 = self.listing("S1"), self.listing("S3")
        public = Media.objects.filter(listing=s1, state="ready").first()
        self.assertEqual(Client().get(public.url("480")).status_code, 200)
        Listing.objects.filter(pk=s1.pk).update(status="pending")
        self.assertEqual(s3.status, "pending")
        self.assertEqual(Client().get(public.url("480")).status_code, 404)
        self.assertEqual(client_for(self.users["alici"]).get(public.url("480")).status_code, 404)
        self.assertEqual(client_for(self.users["satici"]).get(public.url("480")).status_code, 200)
        for variant in ("..", "../../../etc/passwd", "%2e%2e", "orig", "quarantine", "480/../../x"):
            self.assertEqual(client_for(self.users["satici"]).get(f"/medya/{public.pk}/{variant}/").status_code, 404, variant)

    def test_baskasinin_konusmasi_okunamaz_yazilamaz(self):
        buyer = client_for(self.users["alici"])
        s2 = self.listing("S2")
        started = post_json(buyer, f"/islem/{s2.pk}/mesaj/", {"body": "Merhaba, hayvanlar duruyor mu?", "client_uuid": new_uuid()})
        self.assertIn(started.status_code, (200, 201), started.content)
        thread = Thread.objects.get(listing=s2)
        outsider = client_for(self.users["satici"])
        self.assertEqual(outsider.get(f"/mesajlar/{thread.pk}/").status_code, 404)
        self.assertEqual(get_json(outsider, f"/mesajlar/{thread.pk}/").status_code, 404)
        self.assertEqual(post_json(outsider, f"/mesajlar/{thread.pk}/", {"body": "Araya giriyorum", "client_uuid": new_uuid()}).status_code, 404)
        self.assertEqual(post_json(outsider, f"/mesajlar/{thread.pk}/oku/", {"through_id": str(Message.objects.get(thread=thread).pk)}).status_code, 404)
        self.assertIsNone(Message.objects.get(thread=thread).read_at)
        self.assertEqual(Message.objects.filter(thread=thread).count(), 1)
        self.assertNotIn("hayvanlar duruyor", outsider.get("/mesajlar/").content.decode())

    def test_baskasinin_bildirimi_ve_verisi(self):
        buyer = client_for(self.users["alici"])
        post_json(buyer, f"/islem/{self.listing('S2').pk}/mesaj/", {"body": "Merhaba, fiyat son mu?", "client_uuid": new_uuid()})
        run_jobs()
        note = Notification.objects.filter(user=self.users["komsu"]).first()
        self.assertIsNotNone(note)
        self.assertEqual(buyer.get(f"/bildirimler/{note.pk}/ac/").status_code, 404)
        self.assertIsNone(Notification.objects.get(pk=note.pk).read_at)
        page = buyer.get("/hesabim/veri/").content.decode() + buyer.get("/hesabim/").content.decode()
        self.assertNotIn(self.users["komsu"].email, page)
        self.assertNotIn(self.users["satici"].email, page)

    def test_e_posta_ve_ozel_alanlar_herkese_acik_sayfada_yok(self):
        seller = self.users["satici"]
        s1 = self.listing("S1")
        for url in (f"/ilan/{s1.pk}/{s1.slug}/", f"/uretici/{seller.pk}/", "/ilanlar/", "/"):
            for client in (Client(), client_for(self.users["alici"])):
                body = client.get(url).content.decode() + get_json(client, url).content.decode()
                self.assertNotIn(seller.email, body, url)
                self.assertNotIn("password", body.lower().replace('type="password"', ""), url)

    def test_alan_enjeksiyonu_rol_ve_durum_degistirmez(self):
        """İstekle gelen fazladan alanlar rol, sahiplik ya da yayın durumunu değiştiremez."""
        anon = Client()
        anon.post("/kayit/", {"email": "yeni@example.test", "password": PASSWORD, "display_name": "Yeni Üye", "accept_terms": "on", "role": "admin", "is_staff": "1", "is_superuser": "1", "verified_at": "2020-01-01", "status": "active"})
        created = User.objects.filter(email="yeni@example.test").first()
        if created is not None:
            self.assertEqual((created.role, created.verified_at, created.status), ("member", None, "active"))
        user = self.users["alici"]
        client = client_for(user)
        client.post("/hesabim/", {"display_name": "Alıcı", "farm_name": "", "bio": "", "role": "admin", "verified_at": "2020-01-01", "email": "x@example.test", "status": "active", "is_staff": "1"})
        user.refresh_from_db()
        self.assertEqual(user.role, "member")
        self.assertNotEqual(user.email, "x@example.test")
        draft = post_json(client, "/ilan-ver/", {"kind": "sale", "species": "sheep", "breed": "merinos", "purpose": "breeding", "sex": "female", "qty": "3", "age_min": "365", "age_max": "400", "age_unit": "day", "status": "active", "owner": str(self.users["satici"].pk), "published_at": "2026-01-01", "view_count": 999})
        self.assertEqual(draft.status_code, 201, draft.content)
        listing = Listing.objects.get(pk=draft.json()["data"]["id"])
        self.assertEqual((listing.status, listing.owner_id, listing.published_at), ("draft", user.pk, None))


class GirdiSinamalari(DemoTestCase):
    def test_arama_parametreleri_bozuk_girdiyle_cokmez(self):
        client = Client()
        params = ["q", "province", "district", "radius_km", "species", "breed", "purpose", "sex", "price_min", "price_max", "qty_min", "qty_max", "sort", "page", "age_min", "age_max", "split", "kind"]
        for payload in PAYLOADS:
            for base in ("/ilanlar/", "/talepler/", "/api/ilceler/", "/kiyasla/", "/"):
                for accept in ({}, {"HTTP_ACCEPT": "application/json"}):
                    got = client.get(base, {p: payload for p in params} | {"ids": payload, "id": payload}, **accept)
                    self.assertLess(got.status_code, 500, (base, payload[:20]))
            for param in params:
                self.assertLess(client.get("/ilanlar/", {param: payload}).status_code, 500, (param, payload[:20]))

    def test_yansiyan_girdi_kacislanir(self):
        probe = '"><script>alert(1)</script><img src=x onerror=alert(2)>'
        client = Client()
        for url in ("/ilanlar/", "/talepler/", "/giris/", "/kayit/", "/sifremi-unuttum/"):
            body = client.get(url, {"q": probe, "next": probe, "email": probe, "sort": probe, "province": probe}).content.decode()
            self.assertNotIn("<script>alert(1)", body, url)
            self.assertNotIn("<img src=x", body, url)
        body = client.post("/giris/", {"email": probe, "password": probe, "next": probe}).content.decode()
        self.assertNotIn("<script>alert(1)", body)

    def test_saklanan_girdi_kacislanir(self):
        probe = "<script>alert(1)</script><img src=x onerror=alert(2)>"
        seller = self.users["satici"]
        User.objects.filter(pk=seller.pk).update(display_name=probe[:25], farm_name=probe[:25], bio=probe)
        s1 = self.listing("S1")
        Listing.objects.filter(pk=s1.pk).update(title=probe, description=probe + " açıklama")
        buyer = client_for(self.users["alici"])
        post_json(buyer, f"/islem/{s1.pk}/mesaj/", {"body": probe + " merhaba", "client_uuid": new_uuid()})
        run_jobs()
        thread = Thread.objects.filter(listing=s1).first()
        owner = client_for(seller)
        pages = [(Client(), f"/ilan/{s1.pk}/{s1.slug}/"), (Client(), "/ilanlar/"), (Client(), "/"), (Client(), f"/uretici/{seller.pk}/"), (Client(), "/sitemap.xml"), (owner, "/mesajlar/"), (owner, "/bildirimler/"), (owner, "/hesabim/"), (owner, "/hesabim/ilanlar/"), (buyer, "/favoriler/")]
        if thread:
            pages.append((owner, f"/mesajlar/{thread.pk}/"))
        mod = next(u for u in self.users.values() if u.role in ("mod", "admin"))
        pages += [(client_for(mod), "/yonetim/"), (client_for(mod), f"/yonetim/uye/{seller.pk}/")]
        for client, url in pages:
            body = client.get(url).content.decode()
            self.assertNotIn("<script>alert(1)", body, url)
            self.assertNotIn("<img src=x", body, url)

    def test_donus_adresi_disari_yonlendirmez(self):
        user = self.users["alici"]
        for target in ("https://evil.example/", "//evil.example/", "/\\evil.example/", "///evil.example", "javascript:alert(1)", "http:evil.example", "/%2f%2fevil.example", "\\\\evil.example", " //evil.example", "/\t/evil.example"):
            client = Client()
            got = client.post("/giris/", {"email": user.email, "password": PASSWORD, "next": target})
            self.assertEqual(got.status_code, 303 if got.status_code == 303 else 302, target)
            location = got["Location"]
            self.assertTrue(location.startswith("/") and not location.startswith(("//", "/\\")) and "evil" not in location.split("?")[0].split("/")[1:2], (target, location))
            self.assertNotIn("\t", location)
            got = client_for(user).get("/giris/", {"next": target})
            self.assertFalse(got.get("Location", "/").startswith(("http", "//", "java")), target)

    def test_yanlis_yontem_ve_bozuk_govde(self):
        client = client_for(self.users["alici"])
        s1 = self.listing("S1")
        for url in (f"/islem/{s1.pk}/favori/", f"/islem/{s1.pk}/mesaj/", "/bildir/", "/islem/kiyasla/", "/bildirimler/oku/", "/hesabim/kapat/"):
            self.assertIn(client.get(url).status_code, (405, 404, 200, 302), url)
            for body in ("{", "[1,2,3]", '"x"', "null", "\x00\x01", '{"a":' * 2000):
                got = client.post(url, body, content_type="application/json", HTTP_ACCEPT="application/json")
                self.assertLess(got.status_code, 500, (url, body[:10]))
                self.assertGreaterEqual(got.status_code, 400, (url, body[:10]))
        self.assertTrue(User.objects.get(pk=self.users["alici"].pk).status == "active")
        self.assertEqual(client.get(f"/islem/{s1.pk}/favori/").status_code, 405)
        self.assertEqual(client.get("/cikis/").status_code, 405)


class OturumVeHesap(DemoTestCase):
    def test_csrf_tum_yazma_yollarinda_zorunlu(self):
        user = self.users["satici"]
        client = Client(enforce_csrf_checks=True)
        client.force_login(user)
        s1 = self.listing("S1")
        for route in routes():
            url = fill(route, str(s1.pk))
            for kwargs in ({"data": {"version": s1.version, "action": "withdraw", "password": PASSWORD}}, {"data": f'{{"version": {s1.version}, "action": "withdraw"}}', "content_type": "application/json"}, {"data": '{"action":"withdraw"}', "content_type": "text/plain"}):
                got = client.post(url, HTTP_ACCEPT="application/json", **kwargs)
                self.assertIn(got.status_code, (403, 404, 405), url)
        self.assertEqual(Listing.objects.get(pk=s1.pk).status, "active")
        self.assertEqual(User.objects.get(pk=user.pk).status, "active")

    def test_giriste_oturum_kimligi_yenilenir_cikista_gecersizlesir(self):
        client = Client()
        client.get("/giris/")
        session = client.session
        session["iz"] = "1"
        session.save()
        before = client.cookies["sessionid"].value
        got = client.post("/giris/", {"email": self.users["alici"].email, "password": PASSWORD})
        self.assertIn(got.status_code, (302, 303))
        after = client.cookies["sessionid"].value
        self.assertNotEqual(before, after)
        self.assertIn("HttpOnly", str(client.cookies["sessionid"]))
        self.assertIn("SameSite=Lax", str(client.cookies["sessionid"]))
        self.assertEqual(client.get("/hesabim/").status_code, 200)
        client.post("/cikis/")
        stolen = Client()
        stolen.cookies["sessionid"] = after
        self.assertEqual(stolen.get("/hesabim/").status_code, 302)

    def test_parola_degisince_ve_hesap_askiya_alininca_oturum_duser(self):
        user = self.users["alici"]
        client = client_for(user)
        self.assertEqual(client.get("/hesabim/").status_code, 200)
        user.set_password("Yepyeni-Parola-77")
        user.save()
        self.assertEqual(client.get("/hesabim/").status_code, 302)
        other = self.users["komsu"]
        client = client_for(other)
        User.objects.filter(pk=other.pk).update(status="suspended")
        s1 = self.listing("S1")
        self.assertNotEqual(post_json(client, f"/islem/{s1.pk}/mesaj/", {"body": "Askıdayken mesaj", "client_uuid": new_uuid()}).status_code // 100, 2)
        self.assertEqual(Message.objects.filter(author=other, body="Askıdayken mesaj").count(), 0)
        self.assertNotEqual(post_json(client, "/ilan-ver/", {"kind": "sale", "species": "sheep", "breed": "merinos", "purpose": "breeding", "sex": "female", "qty": "3", "age_min": "365", "age_max": "400", "age_unit": "day"}).status_code, 201)
        self.assertNotEqual(Client().post("/giris/", {"email": other.email, "password": PASSWORD}).status_code // 100, 3)

    def test_hesap_var_mi_belli_olmaz(self):
        client = Client()
        known = client.post("/sifremi-unuttum/", {"email": self.users["alici"].email})
        unknown = Client().post("/sifremi-unuttum/", {"email": "yok-boyle-biri@example.test"})
        self.assertEqual(known.status_code, unknown.status_code)
        self.assertEqual(known.get("Location"), unknown.get("Location"))
        strip = lambda r: re.sub(r'value="[^"]*"|[0-9a-f]{32}', "", r.content.decode())  # noqa: E731
        self.assertEqual(strip(known), strip(unknown))
        bad_pass = Client().post("/giris/", {"email": self.users["alici"].email, "password": "yanlis-parola-1"})
        bad_user = Client().post("/giris/", {"email": "yok-boyle-biri@example.test", "password": "yanlis-parola-1"})
        self.assertEqual(bad_pass.status_code, bad_user.status_code)
        clean = lambda r, e: strip(r).replace(e, "")  # noqa: E731
        self.assertEqual(clean(bad_pass, self.users["alici"].email), clean(bad_user, "yok-boyle-biri@example.test"))
        mail.outbox.clear()
        taken = Client().post("/kayit/", {"email": self.users["alici"].email, "password": PASSWORD, "display_name": "Sahte Kişi", "accept_terms": "on"})
        fresh = Client().post("/kayit/", {"email": "taze-uye@example.test", "password": PASSWORD, "display_name": "Sahte Kişi", "accept_terms": "on"})
        self.assertEqual(taken.status_code, fresh.status_code)
        self.assertEqual(taken.get("Location"), fresh.get("Location"))

    def test_parola_yenileme_baglantisi_tek_kullanimlik_ve_digerlerini_iptal_eder(self):
        from apps.accounts import services

        user = self.users["alici"]
        first = services.issue_token(user, "reset")
        second = services.issue_token(user, "reset")
        old_session = client_for(user)
        got = Client().post(f"/sifre-yenile/{second}/", {"password": "Yepyeni-Parola-77", "password2": "Yepyeni-Parola-77"})
        self.assertIn(got.status_code, (302, 303), got.content[:300])
        self.assertEqual(old_session.get("/hesabim/").status_code, 302)  # eski oturum düştü
        for raw in (first, second):
            again = Client().post(f"/sifre-yenile/{raw}/", {"password": "Baska-Bir-Parola-88", "password2": "Baska-Bir-Parola-88"})
            self.assertNotIn(again.status_code, (302, 303), "kullanılmış ya da eski bağlantı çalıştı")
        user.refresh_from_db()
        self.assertTrue(user.check_password("Yepyeni-Parola-77"))
        self.assertEqual(Client().get("/sifre-yenile/" + "a" * 43 + "/").status_code in (400, 404, 410), True)
        self.assertEqual(Client().get("/dogrula/" + "a" * 43 + "/").status_code in (400, 404, 410), True)

    def test_zayif_parola_reddedilir(self):
        for weak in ("12345678901", "parola", "password123", "alici@example.test"):
            Client().post("/kayit/", {"email": "zayif@example.test", "password": weak, "display_name": "Zayıf Parola", "accept_terms": "on"})
            self.assertFalse(User.objects.filter(email="zayif@example.test").exists(), weak)

    def test_kayit_ve_parola_sifirlama_hiz_siniri(self):
        codes = [Client().post("/kayit/", {"email": f"toplu{i}@example.test", "password": PASSWORD, "display_name": "Toplu Kayıt", "accept_terms": "on"}).status_code for i in range(40)]
        self.assertIn(429, codes, "aynı adresten sınırsız hesap açılabiliyor")
        codes = [Client().post("/sifremi-unuttum/", {"email": f"yok{i}@example.test"}).status_code for i in range(40)]
        self.assertIn(429, codes, "parola sıfırlama ucu sınırsız çağrılabiliyor")


class DosyaYukleme(DemoTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.users["alici"]
        self.client_ = client_for(self.user)
        draft = post_json(self.client_, "/ilan-ver/", {"kind": "sale", "species": "sheep", "breed": "merinos", "purpose": "breeding", "sex": "female", "qty": "3", "age_min": "365", "age_max": "400", "age_unit": "day"})
        self.listing_id = draft.json()["data"]["id"]

    def _upload(self, name, content, content_type):
        from django.core.files.uploadedfile import SimpleUploadedFile

        version = Listing.objects.get(pk=self.listing_id).version
        return self.client_.post(f"/islem/{self.listing_id}/medya/", {"version": version, "file": SimpleUploadedFile(name, content, content_type=content_type)}, HTTP_ACCEPT="application/json")

    def test_tehlikeli_dosyalar_reddedilir(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(1)</script></svg>'
        html = b"<html><script>alert(1)</script></html>"
        for name, content, ctype in (
            ("resim.svg", svg, "image/svg+xml"), ("resim.jpg", svg, "image/jpeg"), ("sayfa.html", html, "text/html"), ("resim.jpg", html, "image/jpeg"),
            ("kabuk.php", b"<?php system($_GET[0]); ?>", "image/jpeg"), ("resim.jpg.php", b"\xff\xd8\xff<?php ?>", "image/jpeg"), ("a.exe", b"MZ" + b"\0" * 300, "image/png"),
            ("../../../../tmp/kacak.jpg", b"GIF89a" + b"0" * 200, "image/jpeg"), ("bos.jpg", b"", "image/jpeg"), ("resim.gif", b"GIF89a" + b"0" * 200, "image/gif"), ("a.tiff", b"II*\x00" + b"\0" * 300, "image/tiff"),
        ):  # fmt: skip
            got = self._upload(name, content, ctype)
            self.assertLess(got.status_code, 500, name)
            if got.status_code == 202:
                run_jobs()
                media = Media.objects.get(pk=got.json()["data"]["media_id"])
                self.assertEqual(media.state, "failed", name)
        self.assertEqual(Media.objects.filter(listing_id=self.listing_id, state="ready").count(), 0)
        self.assertFalse(os.path.exists("/tmp/kacak.jpg"))

    def test_video_kiligindaki_oynatma_listesi_dosya_okutamaz(self):
        from pathlib import Path

        from apps.listings import media as store

        secret = Path(self._media) / "gizli.txt"
        secret.write_text("COK-GIZLI-ICERIK")
        playlist = f"#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:10.0,\nfile://{secret}\n#EXT-X-ENDLIST\n".encode()
        self.assertEqual(self._upload("liste.mp4", playlist, "video/mp4").status_code, 422)  # yüklemede içerik denetimi
        for name, data in (("liste", playlist), ("sahte-mp4", b"\0\0\0\x18ftypmp42" + playlist), ("concat", b"ffconcat version 1.0\nfile " + str(secret).encode())):
            source = Path(self._media) / name
            source.write_bytes(data)
            with self.assertRaises(store.MediaRejected):
                store.process_video(source, Path(self._media) / "cikti" / name)
        self.assertFalse(list((Path(self._media) / "cikti").rglob("*.mp4")))

    def test_konum_ve_cihaz_bilgisi_silinir_dosya_guvenli_sunulur(self):
        from django.conf import settings
        from PIL.ExifTags import IFD

        image = Image.new("RGB", (900, 700), (100, 150, 90))
        exif = image.getexif()
        exif[0x010F] = "GizliCihaz"
        exif[0x0132] = "2026:01:01 10:00:00"
        gps = exif.get_ifd(IFD.GPSInfo)
        gps[1], gps[2], gps[3], gps[4] = "N", (39.0, 55.0, 12.0), "E", (32.0, 51.0, 3.0)
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", exif=exif)
        self.assertIn(b"GizliCihaz", buffer.getvalue())
        got = self._upload("konumlu.jpg", buffer.getvalue(), "image/jpeg")
        self.assertEqual(got.status_code, 202, got.content)
        run_jobs()
        media = Media.objects.get(pk=got.json()["data"]["media_id"])
        self.assertEqual(media.state, "ready", media.error_code)
        stored = [p for p in settings.MEDIA_ROOT.rglob("*") if p.is_file() and "quarantine" not in p.parts and p.suffix in (".webp", ".jpg", ".jpeg", ".png")]
        self.assertTrue(stored)
        for path in stored:
            data = path.read_bytes()
            self.assertNotIn(b"GizliCihaz", data, path)
            with Image.open(path) as saved:
                self.assertFalse(dict(saved.getexif()), path)
                self.assertFalse(saved.getexif().get_ifd(IFD.GPSInfo), path)
        self.assertFalse([p for p in settings.MEDIA_ROOT.rglob("*") if p.is_file() and "quarantine" in p.parts], "karantina dosyası silinmedi")
        served = self.client_.get(media.url("480"))
        self.assertEqual(served.status_code, 200)
        self.assertIn(served["Content-Type"], ("image/webp", "image/jpeg"))
        self.assertEqual(served["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("konumlu", str(served.headers))


class YapilandirmaVeBasliklar(TestCase):
    def test_icerik_guvenlik_politikasi_siki(self):
        response = Client().get("/")
        csp = response["Content-Security-Policy"]
        for needed in ("default-src 'self'", "object-src 'none'", "base-uri 'self'", "form-action 'self'", "frame-ancestors 'none'"):
            self.assertIn(needed, csp)
        for banned in ("unsafe-inline", "unsafe-eval", "*", "data:", "http:"):
            self.assertNotIn(banned, csp.replace("img-src 'self' data:", ""))
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        self.assertIn("geolocation=()", response["Permissions-Policy"])
        self.assertNotIn("Server", response.headers)
        self.assertNotIn("X-Powered-By", response.headers)

    def test_hata_sayfalari_ic_bilgi_sizdirmaz(self):
        for url in ("/olmayan/", "/ilan/x/", "/medya/x/y/", "/ilan/%00/", "/..%2f..%2fetc/passwd", "/static/../config/settings.py", "/static/..%2f..%2f.env", "/.env", "/.git/config", "/yonetim/../.env", "/admin/", "/media/", "/var/"):
            got = Client().get(url)
            body = got.content.decode(errors="replace")
            self.assertIn(got.status_code, (301, 302, 400, 404), url)
            for leak in ("Traceback", "SECRET_KEY", "DATABASES", "/home/", "psycopg", "django.", "site-packages"):
                self.assertNotIn(leak, body, (url, leak))

    def test_uretim_ayarlari(self):
        """Üretim yapılandırmasında çerezler, HTTPS ve ana makine denetimi açık."""
        env = {
            "PATH": os.environ["PATH"], "APP_ENV": "production", "DEBUG": "0", "DEMO_ENABLED": "0", "SECRET_KEY": "k" * 60, "PUBLIC_ORIGIN": "https://denetim.haypar-denetim.com.tr",
            "ALLOWED_HOSTS": "denetim.haypar-denetim.com.tr", "SMTP_HOST": "smtp", "FROM_EMAIL": "bilgi@haypar-denetim.com.tr", "SUPPORT_EMAIL": "destek@haypar-denetim.com.tr", "OPERATOR_NAME": "Deneme", "HOSTING_PROVIDER": "Deneme", "MAIL_PROVIDER": "Deneme", "TRANSFER_NOTE": "Deneme",
            "DATABASE_URL": os.environ.get("DATABASE_URL", ""), "POSTGRES_PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""), "MEDIA_ROOT": "var/media", "STATIC_ROOT": "var/static",
        }  # fmt: skip
        code = (
            "from django.conf import settings as s;"
            "print(s.DEBUG, s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, s.SESSION_COOKIE_HTTPONLY, s.SECURE_SSL_REDIRECT, s.SECURE_HSTS_SECONDS>0, s.ALLOWED_HOSTS, s.DEMO_ENABLED,"
            " 'MD5' in ''.join(s.PASSWORD_HASHERS), len(s.AUTH_PASSWORD_VALIDATORS)>=3)"
        )
        result = subprocess.run([sys.executable, "manage.py", "shell", "-c", code], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        self.assertEqual(result.stdout.strip().splitlines()[-1], "False True True True True True ['denetim.haypar-denetim.com.tr'] False False True")
        for bad in ({"SECRET_KEY": "kisa"}, {"DEBUG": "1"}, {"ALLOWED_HOSTS": "*"}, {"SECRET_KEY": ""}):
            result = subprocess.run([sys.executable, "manage.py", "check"], env=env | bad, capture_output=True, text=True, timeout=120)
            self.assertNotEqual(result.returncode, 0, bad)

    def test_loglara_gizli_bilgi_yazilmaz(self):
        user = make_user("logdeneme")
        with self.assertLogs(level="DEBUG") as captured:
            import logging

            logging.getLogger("haypar").debug("başlangıç")
            Client().post("/giris/", {"email": user.email, "password": "Cok-Gizli-Parola-99"})
            Client().post("/giris/", {"email": user.email, "password": PASSWORD})
            Client().post("/sifremi-unuttum/", {"email": user.email})
            Client().post("/kayit/", {"email": "log2@example.test", "password": "Cok-Gizli-Parola-99", "display_name": "Log İki", "accept_terms": "on"})
        text = "\n".join(captured.output)
        for secret in ("Cok-Gizli-Parola-99", PASSWORD, user.email, "log2@example.test"):
            self.assertNotIn(secret, text)
        for message in mail.outbox:
            for token in re.findall(r"/(?:dogrula|sifre-yenile)/([^/\s]+)/", message.body):
                self.assertNotIn(token, text)
