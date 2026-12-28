import base64

from django.db import connection, transaction
from django.db.utils import DatabaseError
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.core.errors import Conflict, FieldErrors, Forbidden, NotFound
from apps.listings import services as listing_services
from apps.listings.models import ACTIVE, HIDDEN, PENDING, Listing
from apps.messaging import services as messaging
from apps.messaging.models import Notification
from apps.moderation import services
from apps.moderation.models import Appeal, Audit, Report
from tests.base import DemoTestCase, client_for, make_user, new_uuid, post_json


class TwoFactorTests(DemoTestCase):
    def test_uye_yonetimi_goremez(self):
        self.assertEqual(client_for(self.users["alici"]).get("/yonetim/").status_code, 403)
        self.assertEqual(self.client.get("/yonetim/").status_code, 302)

    def test_yetkili_ikinci_adim_olmadan_giremez(self):
        mod = self.users["denetci"]
        client = client_for(mod, otp=False)
        response = client.get("/yonetim/?sekme=sikayet")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/yonetim/iki-adim/"))
        s1 = self.listing("S1")
        blocked = post_json(client, f"/yonetim/ilan/{s1.pk}/", {"version": s1.version, "action": "hide", "reason": "deneme"})
        self.assertIn(blocked.status_code, (302, 403))
        self.assertEqual(self.listing("S1").status, ACTIVE)

    def test_kod_ile_giris_ve_hatali_kod(self):
        mod = self.users["denetci"]
        device = TOTPDevice.objects.get(user=mod, confirmed=True)
        client = client_for(mod, otp=False)
        wrong = client.post("/yonetim/iki-adim/", {"token": "000000"})
        self.assertContains(wrong, "Kod hatalı", status_code=422)
        TOTPDevice.objects.filter(pk=device.pk).update(throttling_failure_count=0, throttling_failure_timestamp=None)
        code = f"{totp(device.bin_key, step=device.step, t0=device.t0, digits=device.digits):06d}"
        self.assertRedirects(client.post("/yonetim/iki-adim/", {"token": code}), "/yonetim/", status_code=303, fetch_redirect_response=False)
        self.assertEqual(client.get("/yonetim/").status_code, 200)

    def test_ilk_kurulumda_gizli_anahtar_gosterilir(self):
        newcomer = make_user("yenidenetci", role="mod")
        client = client_for(newcomer, otp=False)
        page = client.get("/yonetim/iki-adim/")
        device = TOTPDevice.objects.get(user=newcomer)
        self.assertFalse(device.confirmed)
        self.assertContains(page, base64.b32encode(device.bin_key).decode())
        code = f"{totp(device.bin_key, step=device.step, t0=device.t0, digits=device.digits):06d}"
        self.assertEqual(client.post("/yonetim/iki-adim/", {"token": code}).status_code, 303)
        self.assertTrue(TOTPDevice.objects.get(user=newcomer).confirmed)


class DashboardTests(DemoTestCase):
    def test_denetci_ve_yonetici_sekmeleri(self):
        mod, admin = client_for(self.users["denetci"]), client_for(self.users["yonetici"])
        for tab in ("bekleyen", "fiyat", "gizli", "sikayet", "itiraz", "gecmis"):
            self.assertEqual(mod.get(f"/yonetim/?sekme={tab}").status_code, 200, tab)
        for tab in ("uyeler", "olcum", "isler"):
            self.assertEqual(mod.get(f"/yonetim/?sekme={tab}").status_code, 403, tab)
            self.assertEqual(admin.get(f"/yonetim/?sekme={tab}").status_code, 200, tab)
        self.assertEqual(mod.get("/yonetim/?sekme=yok").status_code, 404)
        self.assertContains(mod.get("/yonetim/"), "Kırşehir’de 2 baş damızlık Simental düve")
        self.assertContains(mod.get("/yonetim/?sekme=fiyat"), "Kırşehir’de 2 baş damızlık Simental düve")

    def test_inceleme_ekrani_ve_gerekce_zorunlulugu(self):
        mod = client_for(self.users["denetci"])
        s3 = self.listing("S3")
        page = mod.get(f"/yonetim/ilan/{s3.pk}/")
        self.assertContains(page, "Fiyat benzer ilanlara göre çok düşük")
        self.assertContains(page, s3.description[:30])
        no_reason = post_json(mod, f"/yonetim/ilan/{s3.pk}/", {"version": s3.version, "action": "approve"})
        self.assertIn("reason", no_reason.json()["error"]["fields"])  # fiyat uyarısında gerekçe şart
        for action in ("reject", "hide"):
            self.assertEqual(post_json(mod, f"/yonetim/ilan/{s3.pk}/", {"version": s3.version, "action": action}).status_code, 422)
        done = post_json(mod, f"/yonetim/ilan/{s3.pk}/", {"version": s3.version, "action": "approve", "reason": "Satıcı tutarı doğruladı"})
        self.assertEqual(done.json()["data"]["status"], ACTIVE)
        row = Audit.objects.filter(target_id=s3.pk, action="listing.approve").latest("created_at")
        self.assertEqual((row.reason, row.actor_id), ("Satıcı tutarı doğruladı", self.users["denetci"].pk))

    def test_yetkili_kendi_ilanini_onaylayamaz(self):
        mod = self.users["denetci"]
        s3 = self.listing("S3")
        Listing.objects.filter(pk=s3.pk).update(owner=mod)
        with self.assertRaises(Forbidden):
            listing_services.moderate(mod, s3.pk, s3.version, "approve", "Kendi ilanım")
        self.assertEqual(self.listing("S3").status, PENDING)

    def test_uye_moderasyon_islemi_yapamaz(self):
        s3 = self.listing("S3")
        with self.assertRaises(Forbidden):
            listing_services.moderate(self.users["alici"], s3.pk, s3.version, "approve", "x")
        response = post_json(client_for(self.users["alici"]), f"/yonetim/ilan/{s3.pk}/", {"version": s3.version, "action": "approve"})
        self.assertEqual(response.status_code, 403)


class ReportTests(DemoTestCase):
    def test_ayni_hedefe_tek_acik_sikayet(self):
        buyer = self.users["alici"]
        s1 = self.listing("S1")
        first, created = services.create_report(buyer, listing_id=s1.pk, reason="fraud", note="Kapora istiyor")
        again, created_again = services.create_report(buyer, listing_id=s1.pk, reason="wrong_price", note="")
        self.assertEqual((created, created_again, first.pk), (True, False, again.pk))
        self.assertEqual(Report.objects.count(), 1)
        with self.assertRaises(FieldErrors):
            services.create_report(self.users["satici"], listing_id=s1.pk, reason="fraud")  # kendi ilanı
        with self.assertRaises(FieldErrors):
            services.create_report(buyer, listing_id=self.listing("S2").pk, reason="uydurma")
        with self.assertRaises(NotFound):
            services.create_report(buyer, listing_id=self.listing("S3").pk, reason="fraud")  # yayında olmayan ilan

    def test_karar_gerekceli_ve_iki_tarafa_bildirilir(self):
        buyer, seller, mod = self.users["alici"], self.users["satici"], self.users["denetci"]
        s1 = self.listing("S1")
        report, _ = services.create_report(buyer, listing_id=s1.pk, reason="fraud", note="Kapora istiyor")
        with self.assertRaises(FieldErrors):
            services.decide_report(mod, report.pk, "resolved", "  ")
        services.decide_report(mod, report.pk, "resolved", "Kurallara aykırı bulundu", hide_listing=True)
        self.assertEqual(self.listing("S1").status, HIDDEN)
        self.assertTrue(Notification.objects.filter(user=buyer, type="report_result").exists())
        self.assertTrue(Notification.objects.filter(user=seller, type="hidden").exists())
        with self.assertRaises(Conflict):
            services.decide_report(mod, report.pk, "dismissed", "İkinci karar")
        outcome = client_for(buyer).get(f"/sikayet/{report.pk}/")
        self.assertContains(outcome, "Kurallara aykırı bulundu")
        self.assertEqual(client_for(self.users["komsu"]).get(f"/sikayet/{report.pk}/").status_code, 404)
        self.assertContains(client_for(seller).get(f"/itiraz/{s1.pk}/"), "Kurallara aykırı bulundu")  # itiraz yolu görünür

    def test_reddedilen_sikayette_ilan_sahibine_bilgi_gitmez(self):
        buyer, seller, mod = self.users["alici"], self.users["satici"], self.users["denetci"]
        s1 = self.listing("S1")
        report, _ = services.create_report(buyer, listing_id=s1.pk, reason="other", note="")
        services.decide_report(mod, report.pk, "dismissed", "İhlal bulunmadı")
        self.assertEqual(self.listing("S1").status, ACTIVE)
        self.assertFalse(Notification.objects.filter(user=seller, type__in=["report_action", "hidden"]).exists())
        self.assertEqual(client_for(seller).get(f"/sikayet/{report.pk}/").status_code, 404)

    def test_mesaj_sikayeti_yalniz_taraflara_acik(self):
        buyer, seller, mod = self.users["alici"], self.users["satici"], self.users["denetci"]
        thread, message, _ = messaging.start(buyer, self.listing("S1").pk, "Önce kapora gönder, sonra konuşuruz.", new_uuid())
        with self.assertRaises(NotFound):
            services.create_report(self.users["komsu"], message_id=message.pk, reason="fraud")
        with self.assertRaises(FieldErrors):
            services.create_report(buyer, message_id=message.pk, reason="fraud")  # kendi mesajı
        response = post_json(client_for(seller), "/bildir/", {"message_id": str(message.pk), "reason": "fraud", "note": ""})
        self.assertEqual(response.status_code, 201)
        page = client_for(mod).get("/yonetim/?sekme=sikayet")
        self.assertContains(page, "Önce kapora gönder")  # yalnız şikâyet edilen mesaj incelenir
        services.decide_report(mod, response.json()["data"]["id"], "resolved", "Kapora talebi kurallara aykırı")
        self.assertTrue(Notification.objects.filter(user=buyer, type="report_action").exists())

    def test_gunluk_sikayet_siniri(self):
        buyer = self.users["alici"]
        with self.settings(RATE_LIMITS={"report": (1, 86400)}):
            services.create_report(buyer, listing_id=self.listing("S1").pk, reason="fraud")
            response = post_json(client_for(buyer), "/bildir/", {"listing_id": str(self.listing("S2").pk), "reason": "fraud"})
        self.assertEqual(response.status_code, 429)


class SanctionTests(DemoTestCase):
    def test_askiya_alma_yalniz_yonetici(self):
        seller = self.users["satici"]
        with self.assertRaises(Forbidden):
            services.set_user_status(self.users["denetci"], seller.pk, "suspend", "Deneme")
        response = post_json(client_for(self.users["denetci"]), f"/yonetim/uye/{seller.pk}/", {"action": "suspend", "reason": "Deneme"})
        self.assertEqual(response.status_code, 403)
        with self.assertRaises(Forbidden):
            services.set_user_status(self.users["yonetici"], self.users["yonetici"].pk, "suspend", "Kendim")

    def test_askidaki_uye_giremez_ilanlari_gizlenir_geri_acilir(self):
        from tests.base import PASSWORD

        admin, seller = self.users["yonetici"], self.users["satici"]
        seller.set_password(PASSWORD)
        seller.save()
        active_before = Listing.objects.filter(owner=seller, status=ACTIVE).count()
        self.assertGreater(active_before, 0)
        services.set_user_status(admin, seller.pk, "suspend", "Tekrarlayan kural ihlali")
        self.assertEqual(Listing.objects.filter(owner=seller, status__in=[ACTIVE, PENDING]).count(), 0)
        self.assertEqual(self.client.get(self.listing("S1").get_absolute_url()).status_code, 404)
        login = self.client.post("/giris/", {"email": seller.email, "password": PASSWORD})
        self.assertNotIn(login.status_code, (302, 303))
        self.assertNotIn("_auth_user_id", self.client.session)
        with self.assertRaises(Conflict):
            services.set_user_status(admin, seller.pk, "suspend", "İkinci kez")
        services.set_user_status(admin, seller.pk, "restore", "İtiraz kabul edildi")
        self.assertEqual(Listing.objects.filter(owner=seller, status=ACTIVE).count(), 0)  # ilanlar kendiliğinden yayına dönmez
        actions = list(Audit.objects.filter(target_id=seller.pk).order_by("created_at").values_list("action", flat=True))
        self.assertEqual(actions[-2:], ["user.suspend", "user.restore"])

    def test_itirazi_farkli_yetkili_inceler(self):
        seller, mod, admin = self.users["satici"], self.users["denetci"], self.users["yonetici"]
        s1 = self.listing("S1")
        with self.assertRaises(NotFound):
            services.create_appeal(seller, s1.pk, "Yayındaki ilana itiraz edilemez, bu deneme metni.")
        listing_services.moderate(mod, s1.pk, s1.version, "hide", "Yanıltıcı fotoğraf")
        with self.assertRaises(FieldErrors):
            services.create_appeal(seller, s1.pk, "kısa")
        appeal = services.create_appeal(seller, s1.pk, "Fotoğraflar kendi sürüme ait, geçen hafta çektim.")
        with self.assertRaises(Conflict):
            services.create_appeal(seller, s1.pk, "İkinci itiraz açık itiraz varken açılamaz.")
        with self.assertRaises(Forbidden) as caught:
            services.decide_appeal(mod, appeal.pk, "upheld", "Kararım doğru")
        self.assertEqual(caught.exception.code, "same_reviewer")
        services.decide_appeal(admin, appeal.pk, "overturned", "Fotoğraflar doğrulandı")
        self.assertEqual(self.listing("S1").status, PENDING)  # yeniden incelemeye döner
        self.assertEqual(Appeal.objects.get(pk=appeal.pk).reviewer_id, admin.pk)
        self.assertTrue(Notification.objects.filter(user=seller, type="appeal_result").exists())
        self.assertContains(client_for(seller).get(f"/itiraz/{s1.pk}/"), "Fotoğraflar doğrulandı")


class AuditTests(DemoTestCase):
    def test_audit_degistirilemez_ve_silinemez(self):
        s1 = self.listing("S1")
        listing_services.change_status(self.users["satici"], s1.pk, s1.version, "sold")
        row = Audit.objects.filter(target_id=s1.pk).latest("created_at")
        for statement in ("UPDATE moderation_audit SET reason = 'değişti' WHERE id = %s", "DELETE FROM moderation_audit WHERE id = %s"):
            with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement, [row.pk])
        self.assertEqual(Audit.objects.get(pk=row.pk).reason, row.reason)

    def test_gecmis_sekmesi_kim_ne_zaman_neden(self):
        s1 = self.listing("S1")
        listing_services.moderate(self.users["denetci"], s1.pk, s1.version, "hide", "Sahte ilan şüphesi")
        page = client_for(self.users["denetci"]).get("/yonetim/?sekme=gecmis")
        self.assertContains(page, "Sahte ilan şüphesi")
        self.assertContains(page, self.users["denetci"].display_name)
