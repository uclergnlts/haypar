"""31-Kabul: K01–K20. Her satır ayrı kimlikli testtir."""

import re
import threading
from datetime import timedelta
from unittest import mock

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client, TestCase

from apps.accounts.models import User
from apps.catalog.models import District, Province
from apps.core.errors import AppError, Conflict
from apps.insights.services import enqueue
from apps.listings import selectors
from apps.listings import services as listing_services
from apps.listings.models import ACTIVE, DRAFT, HIDDEN, PENDING, REJECTED, SOLD, Favorite, Listing, Match, Media
from apps.messaging.models import Message, Notification, Thread
from apps.moderation.models import Audit, Report
from tests.base import (
    PASSWORD,
    DemoTestCase,
    DemoTransactionTestCase,
    MediaMixin,
    animal_step,
    client_for,
    get_json,
    image_bytes,
    image_file,
    make_user,
    new_uuid,
    post_json,
    run_jobs,
    video_bytes,
)  # fmt: skip


def create_sale(client, district, total="288.000", qty="12", title="Polatlı’da 12 baş damızlık Merinos", with_photo=True):
    """Taslağı üç adımda doldurur, kimliğini ve sürümünü döndürür."""
    response = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step(qty=qty)})
    assert response.status_code == 201, response.content
    body = response.json()["data"]
    listing_id, version = body["id"], body["version"]
    edit = f"/hesabim/ilanlar/{listing_id}/duzenle/"
    response = post_json(client, edit, {"adim": 2, "version": version, "sale_mode": "bulk", "price_mode": "total", "amount": total, "province": district.province.code, "district": str(district.pk)})
    assert response.status_code == 200, response.content
    version = response.json()["data"]["version"]
    if with_photo:
        response = client.post(f"/islem/{listing_id}/medya/", {"version": version, "file": image_file()}, HTTP_ACCEPT="application/json")
        assert response.status_code == 202, response.content
        version = response.json()["data"]["version"]
        run_jobs()
    response = post_json(client, edit, {"adim": 3, "version": version, "title": title, "description": "Sürü sağlıklı ve bakımlıdır, yerinde görülebilir. Toplu satılır."})
    if with_photo:
        assert response.status_code == 200, response.content
        version = response.json()["data"]["version"]
    return listing_id, version


class K01(DemoTestCase):
    def test_k01_tekrarli_kurulum_veri_cogaltmaz(self):
        before = {"listings": Listing.objects.count(), "media": Media.objects.count(), "users": User.objects.count(), "districts": District.objects.count()}
        self.seed()
        from apps.catalog import seed
        from apps.catalog.models import Breed, Species

        seed.apply(Province, Species, Breed)
        after = {"listings": Listing.objects.count(), "media": Media.objects.count(), "users": User.objects.count(), "districts": District.objects.count()}
        self.assertEqual(before, after)
        self.assertEqual(Listing.objects.filter(title="Polatlı’da 12 baş damızlık Merinos").count(), 1)
        self.assertEqual(Province.objects.count(), 81)
        self.assertEqual(selectors.public("sale").count(), 25)


class K02(MediaMixin, TestCase):
    def test_k02_kayit_dogrulama_ve_token_tekrari(self):
        client = Client()
        response = client.post("/kayit/", {"display_name": "Yeni Üye", "email": "Yeni@Example.test", "password": PASSWORD})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r"/dogrula/[\w-]+/", mail.outbox[0].body).group(0)
        user = User.objects.get(email="yeni@example.test")
        self.assertIsNone(user.verified_at)
        self.assertEqual(client.get(link).status_code, 200)
        self.assertEqual(client.post(link).status_code, 303)
        user.refresh_from_db()
        self.assertIsNotNone(user.verified_at)
        self.assertEqual(client.post(link).status_code, 410)  # ikinci kullanım reddedilir
        self.assertEqual(client.get(link).status_code, 410)


class K03(DemoTestCase):
    def test_k03_taslak_ucuncu_adimda_birakilir(self):
        seller = make_user("ucuncu")
        client = client_for(seller)
        listing_id, _ = create_sale(client, self.district("polatli"))
        again = client_for(seller)  # yeni oturum
        page = again.get(f"/hesabim/ilanlar/{listing_id}/duzenle/?adim=3")
        self.assertContains(page, "Polatlı’da 12 baş damızlık Merinos")
        self.assertContains(page, "Sürü sağlıklı ve bakımlıdır")
        self.assertContains(page, "Kapak")
        listing = Listing.objects.get(pk=listing_id)
        self.assertEqual((listing.status, listing.qty, listing.amount_kurus, listing.completed_step), (DRAFT, 12, 28800000, 3))
        self.assertEqual(listing.media.filter(state="ready").count(), 1)
        self.assertContains(again.get(f"/hesabim/ilanlar/{listing_id}/duzenle/?adim=2"), 'value="288.000"')
        self.assertContains(again.get(f"/hesabim/ilanlar/{listing_id}/duzenle/"), "Kontrol et")


class K04(DemoTestCase):
    def setUp(self):
        super().setUp()
        self.client_ = client_for(make_user("hatali"))

    def test_k04_dosyasiz_satis_gonderilemez(self):
        listing_id, version = create_sale(self.client_, self.district("polatli"), with_photo=False)
        listing = Listing.objects.get(pk=listing_id)
        response = post_json(self.client_, f"/islem/{listing_id}/durum/", {"version": listing.version, "action": "submit", "accepted_info": True, "accepted_rules": True})
        self.assertEqual(response.status_code, 422)
        self.assertIn("media", response.json()["error"]["fields"])
        self.assertEqual(Listing.objects.get(pk=listing_id).status, DRAFT)

    def test_k04_negatif_fiyat(self):
        response = post_json(self.client_, "/ilan-ver/", {"kind": "sale", **animal_step()})
        data = response.json()["data"]
        district = self.district("polatli")
        for bad in ("-100", "0", "1e5", "288.00"):
            response = post_json(self.client_, f"/hesabim/ilanlar/{data['id']}/duzenle/", {"adim": 2, "version": data["version"], "sale_mode": "bulk", "price_mode": "total", "amount": bad, "province": "06", "district": str(district.pk)})
            self.assertEqual(response.status_code, 422, bad)
            self.assertIn("amount", response.json()["error"]["fields"])
        self.assertIsNone(Listing.objects.get(pk=data["id"]).amount_kurus)

    def test_k04_ters_yas(self):
        response = post_json(self.client_, "/ilan-ver/", {"kind": "sale", **animal_step(age_min="500", age_max="300")})
        self.assertEqual(response.status_code, 422)
        self.assertIn("age_max", response.json()["error"]["fields"])

    def test_k04_yanlis_turde_irk(self):
        response = post_json(self.client_, "/ilan-ver/", {"kind": "sale", **animal_step(species="cattle", breed="merinos")})
        self.assertEqual(response.status_code, 422)
        self.assertIn("breed", response.json()["error"]["fields"])
        self.assertFalse(Listing.objects.filter(owner__email="hatali@example.test").exists())


class K05(DemoTestCase):
    def test_k05_yuz_tl_uc_bas(self):
        listing = self.listing("S1")
        Listing.objects.filter(pk=listing.pk).update(qty=3, amount_kurus=10000, price_mode="total")
        listing.refresh_from_db()
        self.assertEqual(selectors.price_view(listing)["unit"], "≈33,33 TL/baş")
        anonymous = Client()
        ids = lambda cap: {row["id"] for row in get_json(anonymous, "/ilanlar/", {"species": "sheep", "max_price": cap}).json()["data"]}  # noqa: E731
        self.assertNotIn(str(listing.pk), ids(3333))  # 33,33 TL üst sınırında elenir
        self.assertIn(str(listing.pk), ids(3334))
        self.assertContains(anonymous.get(listing.get_absolute_url()), "≈33,33 TL/baş")


class K06(DemoTestCase):
    def test_k06_s3_onay_yetkisi(self):
        s3 = self.listing("S3")
        url = f"/yonetim/ilan/{s3.pk}/"
        body = {"version": s3.version, "action": "approve", "reason": "Fiyat satıcıyla teyit edildi."}
        self.assertEqual(post_json(client_for(self.users["alici"]), url, body).status_code, 403)  # üye
        owner = self.users["satici"]
        owner.role = "mod"
        owner.save()
        response = post_json(client_for(owner), url, body)  # kendi sahibi mod
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (403, "own_listing"))
        independent = client_for(self.users["denetci"])
        response = post_json(independent, url, {"version": s3.version, "action": "approve"})
        self.assertEqual(response.status_code, 422)  # fiyat uyarısında gerekçe zorunlu
        response = post_json(independent, url, body)
        self.assertEqual(response.status_code, 200, response.content)
        s3.refresh_from_db()
        self.assertEqual(s3.status, ACTIVE)
        self.assertTrue(Audit.objects.filter(target_id=s3.pk, action="listing.approve", reason__icontains="teyit").exists())


class K07(DemoTestCase):
    def test_k07_filtreyle_bul_ve_yenile(self):
        client = Client()
        params = {"species": "sheep", "province": "06", "max_price": "2500000", "sort": "price_asc"}
        for _ in range(2):  # ikinci tur sayfayı yenilemektir
            data = get_json(client, "/ilanlar/", params).json()
            ids = [row["id"] for row in data["data"]]
            self.assertIn(str(self.listing("S1").pk), ids)
            self.assertNotIn(str(self.listing("S2").pk), ids)
            page = client.get("/ilanlar/", params)
            self.assertContains(page, "Polatlı’da 12 baş damızlık Merinos")
            self.assertNotContains(page, "Haymana’da 20 baş damızlık Merinos koyun")
            self.assertContains(page, 'value="25.000"')  # filtre korunur
            self.assertContains(page, "En çok 25.000 TL")
        self.assertEqual(data["meta"]["total"], 4)  # S1 ve 20.000, 22.000, 24.000 TL'lik üç örnek


class K08(DemoTestCase):
    def test_k08_yaricap(self):
        client = Client()
        polatli = self.district("polatli")
        s2 = str(self.listing("S2").pk)
        ids = lambda radius: {r["id"] for r in get_json(client, "/ilanlar/", {"species": "sheep", "province": "06", "district": str(polatli.pk), "radius_km": radius}).json()["data"]}  # noqa: E731
        self.assertIn(s2, ids(50))
        self.assertNotIn(s2, ids(25))


class K09(DemoTestCase):
    def test_k09_eslestirme_iki_kez(self):
        t1, s1 = self.listing("T1"), self.listing("S1")
        Match.objects.all().delete()
        Notification.objects.all().delete()
        for attempt in range(2):
            enqueue("listings.match", f"match-test:{attempt}", {"listing_id": str(t1.pk)})
            run_jobs()
        self.assertEqual(list(Match.objects.filter(want=t1).values_list("sale_id", flat=True)), [s1.pk])
        self.assertEqual(Notification.objects.filter(user=t1.owner, type="match").count(), 1)
        self.assertFalse(Match.objects.filter(sale=self.listing("S2")).exists())  # 25.001 TL tavanı aşar


class K10(DemoTestCase):
    def test_k10_cift_tik_ve_ucuncu_kisi(self):
        buyer = client_for(self.users["alici"])
        s1 = self.listing("S1")
        body = {"body": "Merhaba, sürü hâlâ satılık mı?", "client_uuid": new_uuid()}
        first = post_json(buyer, f"/islem/{s1.pk}/mesaj/", body)
        second = post_json(buyer, f"/islem/{s1.pk}/mesaj/", body)
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        thread = Thread.objects.get(listing=s1)
        self.assertEqual(Message.objects.filter(thread=thread).count(), 1)
        reply = {"body": "Evet, satılık.", "client_uuid": new_uuid()}
        seller = client_for(self.users["satici"])
        self.assertEqual(post_json(seller, f"/mesajlar/{thread.pk}/", reply).status_code, 201)
        self.assertEqual(post_json(seller, f"/mesajlar/{thread.pk}/", reply).status_code, 200)
        self.assertEqual(post_json(seller, f"/mesajlar/{thread.pk}/", {**reply, "body": "Başka metin"}).status_code, 409)
        self.assertEqual(Message.objects.filter(thread=thread).count(), 2)
        third = client_for(self.users["komsu"])
        self.assertEqual(third.get(f"/mesajlar/{thread.pk}/").status_code, 404)
        self.assertEqual(get_json(third, f"/mesajlar/{thread.pk}/").status_code, 404)


class K11(DemoTestCase):
    def test_k11_favori_ve_kapatma(self):
        buyer = client_for(self.users["alici"])
        seller = client_for(self.users["satici"])
        s1 = self.listing("S1")
        self.assertEqual(post_json(buyer, f"/islem/{s1.pk}/favori/", {"enabled": True}).status_code, 200)
        thread_id = post_json(buyer, f"/islem/{s1.pk}/mesaj/", {"body": "Yerinde görebilir miyim?", "client_uuid": new_uuid()}).json()["data"]["thread_id"]
        self.assertEqual(post_json(seller, f"/islem/{s1.pk}/durum/", {"version": s1.version, "action": "sold"}).status_code, 200)
        listed = {row["id"] for row in get_json(Client(), "/ilanlar/", {"species": "sheep"}).json()["data"]}
        self.assertNotIn(str(s1.pk), listed)  # listeden düşer
        self.assertContains(buyer.get("/favoriler/"), "Artık yayında değil")  # favori pasif
        self.assertTrue(Favorite.objects.filter(listing=s1).exists())
        response = post_json(buyer, f"/mesajlar/{thread_id}/", {"body": "Hâlâ duruyor mu?", "client_uuid": new_uuid()})
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "thread_readonly"))
        self.assertContains(buyer.get(f"/mesajlar/{thread_id}/"), "salt okunur")
        self.assertEqual(Client().get(s1.get_absolute_url()).status_code, 410)


class K12(DemoTransactionTestCase):
    def test_k12_eszamanli_onay_ve_ret(self):
        s3 = self.listing("S3")
        mods = [self.users["denetci"], self.users["yonetici"]]
        barrier = threading.Barrier(2)
        results = []

        def work(actor, action):
            try:
                barrier.wait(timeout=10)
                listing_services.moderate(actor, s3.pk, s3.version, action, "Gerekçe: eşzamanlı deneme")
                results.append("ok")
            except Conflict as exc:
                results.append(exc.code)
            except AppError as exc:
                results.append("hata:" + exc.code)
            finally:
                connection.close()

        threads = [threading.Thread(target=work, args=(mods[0], "approve")), threading.Thread(target=work, args=(mods[1], "reject"))]
        [t.start() for t in threads]
        [t.join(timeout=30) for t in threads]
        self.assertEqual(sorted(results), ["ok", "stale_version"])
        s3.refresh_from_db()
        self.assertIn(s3.status, (ACTIVE, REJECTED))
        self.assertEqual(Audit.objects.filter(target_id=s3.pk, action__in=["listing.approve", "listing.reject"]).count(), 1)
        response = post_json(client_for(mods[0]), f"/yonetim/ilan/{s3.pk}/", {"version": s3.version - 1, "action": "hide", "reason": "eski sürüm"})
        self.assertEqual(response.status_code, 409)


class K13(DemoTestCase):
    def setUp(self):
        super().setUp()
        self.user = make_user("medyaci")
        self.client_ = client_for(self.user)
        data = post_json(self.client_, "/ilan-ver/", {"kind": "sale", **animal_step()}).json()["data"]
        self.listing_id, self.version = data["id"], data["version"]

    def _upload(self, name, content, content_type):
        response = self.client_.post(f"/islem/{self.listing_id}/medya/", {"version": Listing.objects.get(pk=self.listing_id).version, "file": SimpleUploadedFile(name, content, content_type=content_type)}, HTTP_ACCEPT="application/json")
        return response

    def test_k13_govdesi_bozuk_fotograf(self):
        whole = image_bytes(size=(1200, 900))
        response = self._upload("bozuk.jpg", whole[: len(whole) // 3], "image/jpeg")
        self.assertEqual(response.status_code, 202)
        run_jobs()
        media = Media.objects.get(pk=response.json()["data"]["media_id"])
        self.assertEqual((media.state, media.error_code), ("failed", "corrupt_image"))
        self.assertEqual(Client().get(media.url("480")).status_code, 404)
        self.assertEqual(self._upload("sahte.jpg", b"GIF89a" + b"0" * 200, "image/jpeg").status_code, 422)  # içerik ve uzantı uyuşmaz

    def test_k13_otuz_bir_saniyelik_video(self):
        response = self._upload("uzun.mp4", video_bytes(31), "video/mp4")
        self.assertEqual(response.status_code, 202)
        run_jobs()
        media = Media.objects.get(pk=response.json()["data"]["media_id"])
        self.assertEqual((media.state, media.error_code), ("failed", "too_long"))
        self.assertEqual(self.client_.get(media.url("video")).status_code, 404)

    def test_k13_baskasinin_medya_kimligi(self):
        foreign = Media.objects.filter(listing=self.listing("S1")).first()
        version = Listing.objects.get(pk=self.listing_id).version
        self.assertEqual(post_json(self.client_, f"/islem/{self.listing_id}/medya-duzenle/", {"version": version, "remove_id": str(foreign.pk)}).status_code, 404)
        self.assertEqual(post_json(self.client_, f"/islem/{self.listing_id}/medya-duzenle/", {"version": version, "media_ids": [str(foreign.pk)]}).status_code, 404)
        self.assertTrue(Media.objects.filter(pk=foreign.pk, listing=self.listing("S1")).exists())
        self.assertEqual(Media.objects.filter(listing_id=self.listing_id, state="ready").count(), 0)
        self.assertEqual(Listing.objects.get(pk=self.listing_id).status, DRAFT)


class K14(DemoTestCase):
    def test_k14_engelle_sikayet_gizle(self):
        buyer_user, seller_user = self.users["alici"], self.users["komsu"]
        buyer = client_for(buyer_user)
        s2 = self.listing("S2")
        self.assertEqual(post_json(buyer, f"/engelle/{seller_user.pk}/", {"enabled": True}).status_code, 200)
        response = post_json(buyer, f"/islem/{s2.pk}/mesaj/", {"body": "Merhaba", "client_uuid": new_uuid()})
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (403, "blocked"))  # yeni iletişim kesilir
        response = post_json(buyer, "/bildir/", {"listing_id": str(s2.pk), "reason": "wrong_price", "note": "Fiyat yanlış görünüyor."})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(post_json(buyer, "/bildir/", {"listing_id": str(s2.pk), "reason": "wrong_price"}).status_code, 200)  # açık rapor çoğalmaz
        self.assertEqual(Report.objects.filter(listing=s2).count(), 1)
        report = Report.objects.get(listing=s2)
        mod = client_for(self.users["denetci"])
        response = post_json(mod, f"/yonetim/sikayet/{report.pk}/", {"decision": "resolved", "reason": "Fiyat doğrulanamadı.", "hide_listing": True})
        self.assertEqual(response.status_code, 200, response.content)
        s2.refresh_from_db()
        self.assertEqual(s2.status, HIDDEN)
        for client in (Client(), buyer):  # kayıt herkese kapanır
            self.assertEqual(client.get(s2.get_absolute_url()).status_code, 404)
        self.assertNotIn(str(s2.pk), {r["id"] for r in get_json(Client(), "/ilanlar/", {"species": "sheep"}).json()["data"]})
        self.assertEqual(Client().get(s2.media.first().url("480")).status_code, 404)
        actions = set(Audit.objects.filter(target_id__in=[s2.pk, report.pk, seller_user.pk]).values_list("action", flat=True))
        self.assertTrue({"listing.hide", "report.create", "report.resolved", "block.add"} <= actions, actions)
        self.assertTrue(Notification.objects.filter(user=buyer_user, type="report_result").exists())
        self.assertTrue(Notification.objects.filter(user=seller_user, type="hidden").exists())


class K15(DemoTestCase):
    def test_k15_worker_durmusken_sure_dolar(self):
        s1 = self.listing("S1")
        media = s1.media.first()
        anonymous = Client()
        self.assertEqual(anonymous.get(media.url("480")).status_code, 200)
        with mock.patch("django.utils.timezone.now", return_value=s1.expires_at + timedelta(seconds=1)):
            listed = {row["id"] for row in get_json(anonymous, "/ilanlar/", {"species": "sheep"}).json()["data"]}
            self.assertNotIn(str(s1.pk), listed)
            self.assertEqual(anonymous.get(s1.get_absolute_url()).status_code, 410)
            self.assertEqual(anonymous.get(media.url("480")).status_code, 404)
        self.assertEqual(Listing.objects.get(pk=s1.pk).status, ACTIVE)  # worker çalışmadı, kayıt değişmedi


class K16(DemoTestCase):
    def test_k16_kiyas(self):
        s1 = self.listing("S1")
        result = selectors.medians_for([s1])[s1.pk]
        self.assertEqual((result["n"], result["text"]), (5, "24.000 TL/baş"))
        self.assertContains(Client().get(s1.get_absolute_url()), "Benzer ilanlarda ortanca: <strong>24.000 TL/baş</strong>", html=False)
        owner = self.users["komsu"]
        for code in ("C1", "C2"):
            item = self.listing(code)
            listing_services.change_status(owner, item.pk, item.version, "sold")
        result = selectors.medians_for([s1])[s1.pk]
        self.assertEqual((result["n"], result["enough"]), (3, False))
        self.assertContains(Client().get(s1.get_absolute_url()), "Yeterli veri yok")


class K17(DemoTestCase):
    def test_k17_hesap_kapatma(self):
        user = self.users["satici"]
        old_session = Client()
        self.assertEqual(old_session.post("/giris/", {"email": user.email, "password": PASSWORD}).status_code, 303)
        other_session = Client()
        other_session.post("/giris/", {"email": user.email, "password": PASSWORD})
        self.assertEqual(Client().get(f"/uretici/{user.pk}/").status_code, 200)
        self.assertEqual(other_session.post("/hesabim/kapat/", {"password": PASSWORD}).status_code, 200)
        response = old_session.get("/hesabim/")
        self.assertEqual(response.status_code, 302)  # eski oturum kapalı
        self.assertIn("/giris/", response["Location"])
        self.assertEqual(Client().get(f"/uretici/{user.pk}/").status_code, 404)  # kamusal profil kapalı
        self.assertEqual(Client().post("/giris/", {"email": user.email, "password": PASSWORD}).status_code, 422)
        self.assertFalse(selectors.public().filter(owner=user).exists())
        self.assertEqual(Client().get(self.listing("S1").get_absolute_url()).status_code, 404)


class K18(DemoTestCase):
    def test_k18_bastan_sona_urun_ornegi(self):
        """01-Urun başarı örneği: satıcı, alıcı ve bağımsız moderatör."""
        Listing.objects.filter(pk__in=[self.listing(c).pk for c in ("S1", "S2")]).delete()
        seller_user, buyer_user = make_user("polatli-satici"), make_user("yeni-alici")
        seller, buyer, mod = client_for(seller_user), client_for(buyer_user), client_for(self.users["denetci"])
        listing_id, version = create_sale(seller, self.district("polatli"))
        preview = seller.get(f"/hesabim/ilanlar/{listing_id}/duzenle/?adim=4")
        self.assertContains(preview, "288.000 TL toplam · 24.000 TL/baş")  # önizleme
        self.assertContains(preview, "iki yüz seksen sekiz bin Türk lirası")
        self.assertEqual(Client().get(f"/ilan/{listing_id}/x/").status_code, 404)  # bekleyen kayıt anonime kapalı
        response = post_json(seller, f"/islem/{listing_id}/durum/", {"version": version, "action": "submit", "accepted_info": True, "accepted_rules": True})
        self.assertEqual(response.json()["data"]["status"], PENDING)
        self.assertEqual(Client().get(f"/ilan/{listing_id}/x/").status_code, 404)
        version = response.json()["data"]["version"]
        self.assertEqual(post_json(mod, f"/yonetim/ilan/{listing_id}/", {"version": version, "action": "approve"}).status_code, 200)
        url = Listing.objects.get(pk=listing_id).get_absolute_url()
        found = get_json(buyer, "/ilanlar/", {"species": "sheep", "max_price": 2500000}).json()["data"]
        self.assertIn(listing_id, [row["id"] for row in found])  # 25.000 TL üst sınırıyla görür
        detail = buyer.get(url)
        self.assertContains(detail, "24.000 TL/baş")
        self.assertContains(detail, "Yalnız toplu satılır, sürü bölünmez")  # 10 baş isteyen bölünmediğini anlar
        self.assertEqual(post_json(buyer, f"/islem/{listing_id}/favori/", {"enabled": True}).status_code, 200)
        thread_id = post_json(buyer, f"/islem/{listing_id}/mesaj/", {"body": "10 baş alabilir miyim?", "client_uuid": new_uuid()}).json()["data"]["thread_id"]
        self.assertTrue(Notification.objects.filter(user=seller_user, type="message").exists())
        self.assertEqual(post_json(seller, f"/mesajlar/{thread_id}/", {"body": "Sürü bölünmüyor, 12 baş birlikte.", "client_uuid": new_uuid()}).status_code, 201)
        version = Listing.objects.get(pk=listing_id).version
        self.assertEqual(post_json(seller, f"/islem/{listing_id}/durum/", {"version": version, "action": "sold"}).json()["data"]["status"], SOLD)
        self.assertNotIn(listing_id, [r["id"] for r in get_json(buyer, "/ilanlar/", {"species": "sheep"}).json()["data"]])  # liste
        self.assertContains(buyer.get("/favoriler/"), "Artık yayında değil")  # favori
        self.assertContains(buyer.get(f"/mesajlar/{thread_id}/"), "salt okunur")  # sohbet
        from apps.insights.selectors import pilot_metrics

        Listing.objects.filter(pk=listing_id).update(is_demo=False, first_published_at=Listing.objects.get(pk=listing_id).first_published_at - timedelta(days=8))
        from apps.insights.models import Event

        Event.objects.filter(listing_id=listing_id).update(demo=False, at=Listing.objects.get(pk=listing_id).first_published_at + timedelta(hours=3))
        metrics = pilot_metrics()
        self.assertEqual((metrics["observed"], metrics["contacted"], metrics["contact_rate"], metrics["median_hours_to_first_message"]), (1, 1, 100.0, 3.0))  # istatistik, satılan dahil


class K19(DemoTestCase):
    def test_k19_teklif(self):
        seller = client_for(self.users["satici"])
        t1, s1, s2 = self.listing("T1"), self.listing("S1"), self.listing("S2")
        response = post_json(seller, f"/islem/{t1.pk}/mesaj/", {"body": "Teklifim var.", "client_uuid": new_uuid(), "offer_listing_id": str(s2.pk)})
        self.assertEqual(response.status_code, 422)
        self.assertIn("offer_listing_id", response.json()["error"]["fields"])
        self.assertFalse(Thread.objects.filter(listing=t1).exists())
        response = post_json(seller, f"/islem/{t1.pk}/mesaj/", {"body": "12 baş Merinos teklif ediyorum.", "client_uuid": new_uuid(), "offer_listing_id": str(s1.pk)})
        self.assertEqual(response.status_code, 201, response.content)
        thread = Thread.objects.get(listing=t1)
        self.assertEqual((thread.offer_listing_id, thread.initiator_id, thread.owner_id), (s1.pk, self.users["satici"].pk, self.users["alici"].pk))
        self.assertTrue(Notification.objects.filter(user=self.users["alici"], type="offer").exists())
        self.assertContains(client_for(self.users["alici"]).get(f"/mesajlar/{thread.pk}/"), "Teklif edilen ilan")


class K20(DemoTestCase):
    def test_k20_anonim_erisim(self):
        owner = make_user("taslakci")
        listing_id, _ = create_sale(client_for(owner), self.district("polatli"))
        anonymous = Client()
        self.assertEqual(anonymous.get(f"/ilan/{listing_id}/polatli-da-12-bas-damizlik-merinos/").status_code, 404)
        self.assertEqual(get_json(anonymous, f"/ilan/{listing_id}/x/").status_code, 404)
        media = Media.objects.filter(listing_id=listing_id).first()
        self.assertEqual(anonymous.get(media.url("480")).status_code, 404)
        self.assertEqual(client_for(self.users["alici"]).get(media.url("480")).status_code, 404)
        self.assertEqual(client_for(owner).get(media.url("480")).status_code, 200)
        for path in ("/hesabim/ilanlar/", "/mesajlar/", "/favoriler/", "/bildirimler/", "/ilan-ver/", "/yonetim/"):
            response = anonymous.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response["Location"].startswith("/giris/?next="), path)
        self.assertEqual(get_json(anonymous, "/mesajlar/").status_code, 401)
