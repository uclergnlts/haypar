import io
from datetime import timedelta
from unittest import mock

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from PIL import Image

from apps.core.errors import Conflict, FieldErrors, NotFound
from apps.listings import media as store
from apps.listings import rules, selectors, services
from apps.listings.models import ACTIVE, DELETED, DRAFT, EXPIRED, FULFILLED, HIDDEN, PENDING, REJECTED, SOLD, WITHDRAWN, Listing, Match, Media
from apps.messaging.models import Notification
from apps.moderation.models import Audit
from tests.base import DemoTestCase, animal_step, client_for, get_json, image_file, make_user, post_json, run_jobs

ALL = [DRAFT, PENDING, ACTIVE, REJECTED, SOLD, FULFILLED, WITHDRAWN, EXPIRED, HIDDEN]


class StateMachineTests(DemoTestCase):
    def _force(self, listing, status):
        fields = {"status": status}
        if status == EXPIRED:
            fields["expires_at"] = timezone.now() - timedelta(days=1)
        Listing.objects.filter(pk=listing.pk).update(**fields)
        listing.refresh_from_db()
        return listing

    def test_sahip_gecisleri_tablodaki_gibi(self):
        owner = self.users["satici"]
        for action, (allowed, target) in services.OWNER_ACTIONS.items():
            if action == "fulfilled":
                continue
            for status in ALL:
                listing = self._force(self.listing("S1"), status)
                data = {"accepted_info": True, "accepted_rules": True}
                if status in allowed:
                    result = services.change_status(owner, listing.pk, listing.version, action, data)
                    self.assertEqual(result.status, target, (action, status))
                else:
                    with self.assertRaises(Conflict, msg=(action, status)):
                        services.change_status(owner, listing.pk, listing.version, action, data)
                self.seed()

    def test_moderator_gecisleri_tablodaki_gibi(self):
        mod = self.users["denetci"]
        for action, (allowed, target) in services.MOD_ACTIONS.items():
            for status in ALL:
                listing = self._force(self.listing("S1"), status)
                if status in allowed:
                    self.assertEqual(services.moderate(mod, listing.pk, listing.version, action, "Gerekçe").status, target, (action, status))
                else:
                    with self.assertRaises(Conflict, msg=(action, status)):
                        services.moderate(mod, listing.pk, listing.version, action, "Gerekçe")
                self.seed()

    def test_talep_karsilandi_yalniz_talepte(self):
        t1, s1 = self.listing("T1"), self.listing("S1")
        self.assertEqual(services.change_status(self.users["alici"], t1.pk, t1.version, "fulfilled").status, FULFILLED)
        with self.assertRaises(Conflict):
            services.change_status(self.users["satici"], s1.pk, s1.version, "fulfilled")

    def test_onay_tarihleri_ve_ilk_yayin_bir_kere(self):
        mod, owner = self.users["denetci"], self.users["satici"]
        s1 = self.listing("S1")
        first = s1.first_published_at
        s1 = services.change_status(owner, s1.pk, s1.version, "withdraw")
        s1 = services.change_status(owner, s1.pk, s1.version, "submit", {"accepted_info": True, "accepted_rules": True})
        s1 = services.moderate(mod, s1.pk, s1.version, "approve")
        self.assertEqual(s1.first_published_at, first)
        self.assertAlmostEqual((s1.expires_at - s1.published_at).total_seconds(), 30 * 86400, delta=1)
        self.assertGreater(s1.published_at, first)

    def test_eski_surum_409_ve_her_degisim_audit(self):
        s1 = self.listing("S1")
        before = Audit.objects.filter(target_id=s1.pk).count()
        with self.assertRaises(Conflict) as caught:
            services.change_status(self.users["satici"], s1.pk, s1.version - 1, "sold")
        self.assertEqual(caught.exception.code, "stale_version")
        done = services.change_status(self.users["satici"], s1.pk, s1.version, "sold")
        self.assertEqual(done.version, s1.version + 1)
        row = Audit.objects.filter(target_id=s1.pk).latest("created_at")
        self.assertEqual(Audit.objects.filter(target_id=s1.pk).count(), before + 1)
        self.assertEqual((row.action, row.old_state, row.new_state, row.actor_id), ("listing.sold", ACTIVE, SOLD, self.users["satici"].pk))

    def test_baskasinin_ilani_ve_gizli_kayit(self):
        s1 = self.listing("S1")
        with self.assertRaises(NotFound):
            services.change_status(self.users["komsu"], s1.pk, s1.version, "sold")
        s1 = services.moderate(self.users["denetci"], s1.pk, s1.version, "hide", "İnceleme")
        for action in ("submit", "delete", "withdraw", "sold"):  # sahip gizli kaydı aşamaz
            with self.assertRaises(Conflict):
                services.change_status(self.users["satici"], s1.pk, s1.version, action, {"accepted_info": True, "accepted_rules": True})
        with self.assertRaises(Conflict):
            services.save_step(self.users["satici"], s1.pk, 3, s1.version, {"title": "Yeni başlık deneme", "description": "x" * 40})

    def test_duzenleme_yayindaki_ilani_taslaga_alir(self):
        s1 = self.listing("S1")
        client = client_for(self.users["satici"])
        self.assertContains(client.get(s1.edit_url + "?adim=3"), "Kaydedersen ilan yeniden onaylanana kadar görünmez")
        response = post_json(client, s1.edit_url, {"adim": 3, "version": s1.version, "title": "Polatlı’da 12 baş Merinos sürüsü", "description": s1.description})
        self.assertEqual(response.json()["data"]["status"], DRAFT)
        self.assertEqual(Client().get(s1.get_absolute_url()).status_code, 404)
        self.assertNotIn(str(s1.pk), {r["id"] for r in get_json(Client(), "/ilanlar/").json()["data"]})

    def test_iki_sekmede_eski_surum_ezilmez(self):
        s1 = self.listing("S1")
        client = client_for(self.users["satici"])
        body = {"adim": "3", "version": s1.version, "title": "Birinci sekmenin başlığı", "description": s1.description}
        self.assertEqual(client.post(s1.edit_url, body).status_code, 303)
        response = client.post(s1.edit_url, {**body, "title": "İkinci sekmenin başlığı"})
        self.assertContains(response, "Güncel hâli yükle", status_code=409)
        self.assertContains(response, "İkinci sekmenin başlığı", status_code=409)  # yazılan kaybolmaz
        self.assertEqual(Listing.objects.get(pk=s1.pk).title, "Birinci sekmenin başlığı")

    def test_tamamlanmamis_adima_atlanamaz(self):
        client = client_for(make_user("aceleci"))
        data = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step()}).json()["data"]
        edit = f"/hesabim/ilanlar/{data['id']}/duzenle/"
        self.assertRedirects(client.get(edit + "?adim=4"), edit + "?adim=2", fetch_redirect_response=False)
        response = post_json(client, edit, {"adim": 3, "version": data["version"], "title": "Geçerli bir başlık", "description": "y" * 40})
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "step_locked"))

    def test_aktif_kayit_db_kisitlari(self):
        s1 = self.listing("S1")
        for change in ({"amount_kurus": 0}, {"qty": 0}, {"expires_at": None}, {"age_min_days": 900}):
            with self.assertRaises(IntegrityError, msg=change), transaction.atomic():
                Listing.objects.filter(pk=s1.pk).update(**change)

    def test_en_fazla_otuz_acik_kayit(self):
        owner = self.users["satici"]
        s5 = self.listing("S5")
        Listing.objects.filter(pk=s5.pk).update(status=WITHDRAWN)
        with self.settings(MAX_OPEN_LISTINGS=Listing.objects.filter(owner=owner, status__in=[ACTIVE, PENDING]).count()):
            with self.assertRaises(FieldErrors) as caught:
                services.change_status(owner, s5.pk, s5.version, "submit", {"accepted_info": True, "accepted_rules": True})
        self.assertIn("__all__", caught.exception.fields)

    def test_sure_dolumu_isi(self):
        s1 = self.listing("S1")
        Listing.objects.filter(pk=s1.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
        self.assertEqual(services.expire_due(), 1)
        s1.refresh_from_db()
        self.assertEqual(s1.status, EXPIRED)
        resubmitted = services.change_status(self.users["satici"], s1.pk, s1.version, "submit", {"accepted_info": True, "accepted_rules": True})
        self.assertEqual(resubmitted.status, PENDING)  # süre dolunca yeniden incelemeye gönderilebilir

    def test_silinen_kayit_gorunmez(self):
        s5 = self.listing("S5")
        services.change_status(self.users["satici"], s5.pk, s5.version, "delete")
        self.assertEqual(Listing.objects.get(pk=s5.pk).status, DELETED)
        self.assertEqual(client_for(self.users["satici"]).get(s5.get_absolute_url()).status_code, 404)
        self.assertFalse(Media.objects.filter(listing=s5).exists())


class RuleTests(DemoTestCase):
    def test_iletisim_bilgisi_duzeltilmeden_onaylanmaz(self):
        owner, mod = self.users["satici"], self.users["denetci"]
        s1 = self.listing("S1")
        s1 = services.save_step(owner, s1.pk, 3, s1.version, {"title": s1.title, "description": "Sürü bakımlıdır. Bilgi için 0532 111 22 33 numarasını arayın."})
        s1 = services.change_status(owner, s1.pk, s1.version, "submit", {"accepted_info": True, "accepted_rules": True})
        self.assertIn("phone", s1.review_flags)
        with self.assertRaises(FieldErrors):
            services.moderate(mod, s1.pk, s1.version, "approve", "Gerekçe yazsam da olmaz")
        self.assertEqual(services.moderate(mod, s1.pk, s1.version, "reject", "Telefon numarasını kaldır", "description").status, REJECTED)
        page = client_for(owner).get("/hesabim/ilanlar/?sekme=duzeltme")
        self.assertContains(page, "Telefon numarasını kaldır")
        self.assertContains(page, "?adim=3")  # düzeltilecek alana bağlantı

    def test_fiyat_uyarisi_esikleri(self):
        s1 = self.listing("S1")
        self.assertEqual(rules.price_flags(s1), [])
        s3 = self.listing("S3")
        self.assertEqual(rules.price_flags(s3), ["price_low"])  # sığırda 1000 TL altı
        Listing.objects.filter(pk=s1.pk).update(amount_kurus=11 * 900)  # 9 TL/baş altı
        self.assertEqual(rules.price_flags(self.listing("S1")), ["price_low"])
        for index in range(3):  # koyunda diğer aktif ilan sayısını 10'un üstüne çıkar
            row = self.listing("C1")
            row.pk, row._state.adding = None, True
            row.save()
        Listing.objects.filter(pk=s1.pk).update(price_mode="unit", amount_kurus=300000 * 100)
        self.assertEqual(rules.price_flags(self.listing("S1")), ["price_high"])  # ortancanın 10 katı üstü
        Listing.objects.filter(pk=s1.pk).update(amount_kurus=2000 * 100)
        self.assertEqual(rules.price_flags(self.listing("S1")), ["price_low"])  # ortancanın %10 altı

    def test_fiyat_uyarisinda_tutar_yeniden_istenir(self):
        client = client_for(self.users["satici"])
        s3 = self.listing("S3")
        s3 = services.change_status(self.users["satici"], s3.pk, s3.version, "withdraw")
        body = {"version": s3.version, "action": "submit", "accepted_info": True, "accepted_rules": True}
        response = post_json(client, f"/islem/{s3.pk}/durum/", body)
        self.assertIn("price_confirm", response.json()["error"]["fields"])
        self.assertIn("price_confirm", post_json(client, f"/islem/{s3.pk}/durum/", {**body, "price_confirm": "1550"}).json()["error"]["fields"])
        response = post_json(client, f"/islem/{s3.pk}/durum/", {**body, "price_confirm": "155"})
        self.assertEqual(response.json()["data"]["status"], PENDING)
        self.assertEqual(self.listing("S3").review_flags, ["price_low"])

    def test_tur_ozel_alanlar_ve_bilinmeyen_anahtar(self):
        client = client_for(make_user("ozellik"))
        ok = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step(), "attrs": {"live_weight_kg": 65, "pregnancy": "yes", "milk_l_day": "1.5"}})
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(Listing.objects.get(pk=ok.json()["data"]["id"]).attrs, {"live_weight_kg": 65, "pregnancy": "yes", "milk_l_day": 1.5})
        for bad in ({"attrs": {"renk": "beyaz"}}, {"attrs": {"eggs_week": 5}}, {"sex": "male", "attrs": {"pregnancy": "yes"}}, {"attrs": {"live_weight_kg": 5000}}):
            response = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step(), **bad})
            self.assertEqual(response.status_code, 422, bad)
        self.assertEqual(post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step(purpose="egg")}).status_code, 422)  # koyunda yumurta amacı olmaz
        self.assertEqual(post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step(sex="any")}).status_code, 422)
        self.assertEqual(post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step(species="at", breed="")}).status_code, 422)  # serbest tür yok

    def test_tek_tek_satista_adet_fiyati_zorunlu(self):
        client = client_for(make_user("tektek"))
        data = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step()}).json()["data"]
        district = self.district("polatli")
        body = {"adim": 2, "version": data["version"], "sale_mode": "single", "price_mode": "total", "amount": "288.000", "province": "06", "district": str(district.pk)}
        response = post_json(client, f"/hesabim/ilanlar/{data['id']}/duzenle/", body)
        self.assertIn("price_mode", response.json()["error"]["fields"])
        wrong = {**body, "price_mode": "unit", "province": "42"}
        self.assertIn("district", post_json(client, f"/hesabim/ilanlar/{data['id']}/duzenle/", wrong).json()["error"]["fields"])

    def test_talep_medyasiz_ve_birim_tavanli(self):
        client = client_for(make_user("talepci"))
        data = post_json(client, "/ilan-ver/", {"kind": "want", **animal_step(sex="any", breed="")}).json()["data"]
        edit = f"/hesabim/ilanlar/{data['id']}/duzenle/"
        district = self.district("haymana")
        response = post_json(client, edit, {"adim": 2, "version": data["version"], "amount": "25.000", "radius_km": "100", "province": "06", "district": str(district.pk)})
        version = response.json()["data"]["version"]
        upload = client.post(f"/islem/{data['id']}/medya/", {"version": version, "file": image_file()}, HTTP_ACCEPT="application/json")
        self.assertEqual(upload.status_code, 422)
        version = post_json(client, edit, {"adim": 3, "version": version, "title": "Haymana çevresinde koyun arıyorum", "description": "Damızlık koyun arıyorum, ırk fark etmez, yerinde göreceğim."}).json()["data"]["version"]
        done = post_json(client, f"/islem/{data['id']}/durum/", {"version": version, "action": "submit", "accepted_info": True, "accepted_rules": True})
        self.assertEqual(done.json()["data"]["status"], PENDING)
        want = Listing.objects.get(pk=data["id"])
        self.assertEqual((want.price_mode, want.split, want.radius_km, want.breed_id), ("unit", False, 100, None))

    def test_eslesme_kurallari(self):
        t1, s1 = self.listing("T1"), self.listing("S1")
        self.assertTrue(rules.is_match(t1, s1))
        cases = [
            ("sale", {"qty": 11}), ("sale", {"sex": "male"}), ("sale", {"purpose": "meat"}), ("sale", {"age_max_days": 501}), ("sale", {"amount_kurus": 12 * 2500001}),
            ("want", {"qty": 10}), ("want", {"radius_km": None, "district": self.district("haymana")}), ("sale", {"owner": t1.owner}),
        ]  # fmt: skip
        for side, change in cases:
            want, sale = self.listing("T1"), self.listing("S1")
            for key, value in change.items():
                setattr(sale if side == "sale" else want, key, value)
            self.assertFalse(rules.is_match(want, sale), change)
        want, sale = self.listing("T1"), self.listing("S1")
        sale.split, sale.qty = True, 40  # bölünebilir satışta stok talepten fazla olabilir
        sale.price_mode, sale.amount_kurus = "unit", 2400000
        self.assertTrue(rules.is_match(want, sale))
        want.breed = None  # boş ırk tüm ırklar demektir
        self.assertTrue(rules.is_match(want, sale))

    def test_kapanan_ilanin_eslesmesi_silinir(self):
        s1 = self.listing("S1")
        self.assertTrue(Match.objects.filter(sale=s1).exists())
        services.change_status(self.users["satici"], s1.pk, s1.version, "sold")
        run_jobs()
        self.assertFalse(Match.objects.filter(sale=s1).exists())
        self.assertNotContains(client_for(self.users["alici"]).get(self.listing("T1").get_absolute_url()), s1.title)

    def test_eslesme_tercihi_kapaliysa_bildirim_yok(self):
        from apps.listings import matching

        Match.objects.all().delete()
        Notification.objects.all().delete()
        buyer = self.users["alici"]
        buyer.match_opt_in = False
        buyer.save()
        matching.recompute(self.listing("T1").pk)
        self.assertEqual(Match.objects.count(), 1)
        self.assertFalse(Notification.objects.filter(type="match").exists())


class SearchTests(DemoTestCase):
    def _ids(self, **params):
        return {row["id"] for row in get_json(Client(), "/ilanlar/", params).json()["data"]}

    def test_turkce_ve_aksansiz_arama(self):
        s1 = str(self.listing("S1").pk)
        for q in ("POLATLI merinos", "polatli MERİNOS", "Polatlı koyun", "ankara damızlık"):
            self.assertIn(s1, self._ids(q=q), q)
        self.assertNotIn(s1, self._ids(q="polatlı simental"))  # kelimelerin tamamı aranır
        self.assertIn(str(self.listing("F9").pk), self._ids(q="kivircik"))

    def test_adet_yas_video_ve_bolunebilir(self):
        s1, s2, s4 = (str(self.listing(c).pk) for c in ("S1", "S2", "S4"))
        self.assertEqual({s1}, self._ids(species="sheep", min_qty=12, max_qty=12))
        self.assertIn(s1, self._ids(species="sheep", min_days=450, max_days=460))  # aralıklar kesişir
        self.assertNotIn(s1, self._ids(species="sheep", min_days=451))
        self.assertEqual({s4}, self._ids(video=1))
        self.assertIn(s2, self._ids(species="sheep", split=1))
        self.assertNotIn(s1, self._ids(species="sheep", split=1))

    def test_fiyat_sirasi_ve_esitlikte_uuid(self):
        rows = get_json(Client(), "/ilanlar/", {"species": "sheep", "province": "06", "sort": "price_asc"}).json()["data"]
        units = [r["total_kurus"] / r["qty"] for r in rows]
        self.assertEqual(units, sorted(units))
        tied = [r["id"] for r in rows if r["total_kurus"] / r["qty"] == 2400000]
        self.assertEqual(tied, sorted(tied))
        newest = get_json(Client(), "/ilanlar/").json()["data"]
        dates = [r["published_at"] for r in newest]
        self.assertEqual(dates, sorted(dates, reverse=True))

    def test_mesafe_sirasi_ve_komsu_iller(self):
        polatli = self.district("polatli")
        rows = get_json(Client(), "/ilanlar/", {"province": "06", "district": str(polatli.pk), "radius_km": 250, "sort": "distance"}).json()["data"]
        distances = [r["distance_km"] for r in rows]
        self.assertEqual(distances, sorted(distances))
        self.assertTrue({"06", "42", "71", "40"} <= {r["province"] for r in rows})  # komşu iller dahil
        self.assertAlmostEqual(rules.distance_km(polatli, self.district("haymana")), 34.3, delta=0.5)

    def test_sayfalama_ve_meta(self):
        first = get_json(Client(), "/ilanlar/").json()
        self.assertEqual((len(first["data"]), first["meta"]), (24, {"total": 25, "page": 1, "pages": 2}))
        second = get_json(Client(), "/ilanlar/", {"page": 2}).json()
        self.assertEqual(len(second["data"]), 1)
        self.assertFalse({r["id"] for r in first["data"]} & {r["id"] for r in second["data"]})

    def test_gecersiz_parametre_400(self):
        response = get_json(Client(), "/ilanlar/", {"max_price": "ucuz", "sort": "rastgele"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["error"]["fields"]), {"max_price", "sort"})

    def test_tl_ve_ay_girisi_kurus_ve_gune_cevrilir(self):
        response = Client().get("/ilanlar/", {"species": "sheep", "max_tl": "25.000", "min_age": "12", "age_unit": "month"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("max_price=2500000", response["Location"])
        self.assertIn("min_days=360", response["Location"])

    def test_sonuc_yokken_son_filtreyi_kaldirma_onerilir(self):
        page = Client().get("/ilanlar/?species=quail&province=06")
        self.assertContains(page, "“Ankara” filtresini kaldır")
        self.assertContains(page, 'href="/ilanlar/?species=quail"')
        self.assertContains(page, "Bölgeyi kendiliğinden genişletmiyoruz")

    def test_sonuc_sayfasi_en_cok_15_sorgu(self):
        client = client_for(self.users["alici"])
        client.get("/ilanlar/")
        with CaptureQueriesContext(connection) as captured:
            response = client.get("/ilanlar/", {"species": "sheep", "province": "06", "max_price": 2500000})
        self.assertEqual(response.status_code, 200)
        self.assertLessEqual(len(captured), 15, [q["sql"][:90] for q in captured])

    def test_talep_listesi_ve_detay(self):
        rows = get_json(Client(), "/talepler/", {"species": "sheep", "province": "06"}).json()["data"]
        self.assertEqual([r["title"] for r in rows], ["Polatlı çevresinde 12 baş damızlık Merinos arıyorum"])
        page = Client().get(self.listing("T1").get_absolute_url())
        for text in ("En çok 25.000 TL/baş", "12 baş", "yaklaşık 50 km", "Teklif gönder"):
            self.assertContains(page, text)

    def test_eski_slug_301_ve_canonical(self):
        s1 = self.listing("S1")
        response = Client().get(f"/ilan/{s1.pk}/eski-baslik/")
        self.assertEqual((response.status_code, response["Location"]), (301, s1.get_absolute_url()))
        self.assertContains(Client().get(s1.get_absolute_url()), f'rel="canonical" href="{settings.PUBLIC_ORIGIN}{s1.get_absolute_url()}"')

    def test_ana_sayfa_en_yeni_sekiz(self):
        page = Client().get("/")
        self.assertContains(page, "Yakınındaki hayvanları bul")
        self.assertEqual(page.content.decode().count('<article class="card'), 8)
        self.assertContains(page, "Demo verisi") if settings.DEMO_ENABLED else None

    def test_bos_bolge(self):
        Listing.objects.all().delete()
        page = Client().get("/")
        self.assertContains(page, "Bu bölgede henüz ilan yok")
        self.assertContains(page, "Alım talebi oluştur")


class CompareAndProfileTests(DemoTestCase):
    def test_kiyas_en_cok_uc_ve_ayni_tur(self):
        client = Client()
        for code in ("S1", "S2", "C1"):
            self.assertEqual(post_json(client, "/islem/kiyasla/", {"listing_id": str(self.listing(code).pk), "enabled": True}).status_code, 200)
        self.assertEqual(post_json(client, "/islem/kiyasla/", {"listing_id": str(self.listing("C2").pk), "enabled": True}).json()["error"]["code"], "compare_full")
        self.assertEqual(post_json(client, "/islem/kiyasla/", {"listing_id": str(self.listing("C1").pk), "enabled": False}).status_code, 200)
        response = post_json(client, "/islem/kiyasla/", {"listing_id": str(self.listing("S4").pk), "enabled": True})
        self.assertIn("Önce mevcut karşılaştırmayı temizle", response.json()["error"]["fields"]["listing_id"][0])
        s1 = self.listing("S1")
        services.change_status(self.users["satici"], s1.pk, s1.version, "sold")
        page = client.get("/kiyasla/")
        self.assertContains(page, "Artık yayında değil")  # inaktif ilan işaretlenir
        self.assertContains(page, "24.000 TL/baş")
        self.assertContains(page, "Çıkar")

    def test_uretici_profili_yalniz_kamusal_bilgi(self):
        owner = self.users["satici"]
        page = Client().get(f"/uretici/{owner.pk}/")
        self.assertContains(page, "Satıcı Çiftliği (demo)")
        self.assertContains(page, "Polatlı’da 12 baş damızlık Merinos")
        self.assertNotContains(page, owner.email)
        self.assertNotContains(page, "Kırşehir’de 2 baş damızlık Simental düve")  # bekleyen ilan görünmez

    def test_kendi_ilaninda_ilani_yonet(self):
        s1 = self.listing("S1")
        self.assertContains(client_for(self.users["satici"]).get(s1.get_absolute_url()), "İlanı yönet")
        other = client_for(self.users["alici"]).get(s1.get_absolute_url())
        self.assertNotContains(other, "İlanı yönet")
        self.assertContains(other, "Hayvanı yerinde görmeden kapora göndermeyin")

    def test_son_uc_gunde_kalan_sure(self):
        s1 = self.listing("S1")
        Listing.objects.filter(pk=s1.pk).update(expires_at=timezone.now() + timedelta(days=2, hours=3))
        self.assertContains(client_for(self.users["satici"]).get("/hesabim/ilanlar/"), "bitmesine 3 gün kaldı")

    def test_onay_sayfasi_basligi_icerir(self):
        s1 = self.listing("S1")
        page = client_for(self.users["satici"]).get(f"/hesabim/ilanlar/{s1.pk}/onay/?islem=sold")
        self.assertContains(page, s1.title)
        self.assertContains(page, "satıldı olarak işaretlemek istiyor musun")


class MediaTests(DemoTestCase):
    def test_exif_silinir_ve_uc_genislik_uretilir(self):
        client = client_for(make_user("fotografci"))
        data = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step()}).json()["data"]
        buffer = io.BytesIO()
        image = Image.new("RGB", (2400, 1800), (200, 180, 150))
        exif = image.getexif()
        exif[0x010F] = "GizliCihaz"
        exif[0x8825] = {1: "N", 2: (39.0, 35.0, 0.0)}
        image.save(buffer, "JPEG", exif=exif)
        upload = SimpleUploadedFile("konumlu.jpg", buffer.getvalue(), content_type="image/jpeg")
        response = client.post(f"/islem/{data['id']}/medya/", {"version": data["version"], "file": upload}, HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 202)
        media = Media.objects.get(pk=response.json()["data"]["media_id"])
        source = store.quarantine_path(media.source_key)
        self.assertTrue(source.exists())
        self.assertFalse(str(store.quarantine_path(media.source_key)).startswith(str(settings.STATIC_ROOT)))
        run_jobs()
        media.refresh_from_db()
        self.assertEqual((media.state, media.source_key), ("ready", ""))
        widths = []
        for variant in ("480", "960", "1600"):
            with Image.open(store.variant_path(media, variant)) as out:
                widths.append(out.width)
                self.assertEqual(dict(out.getexif()), {})
        self.assertEqual(widths, [480, 960, 1600])
        self.assertFalse(source.exists())  # kaynak temizlenir
        status = get_json(client, f"/islem/{data['id']}/medya/").json()
        self.assertEqual(status["data"][0]["state"], "ready")

    def test_boyut_ve_adet_sinirlari(self):
        client = client_for(make_user("coklu"))
        data = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step()}).json()["data"]
        version = data["version"]
        with self.settings(MAX_IMAGE_BYTES=1000):
            too_big = client.post(f"/islem/{data['id']}/medya/", {"version": version, "file": image_file()}, HTTP_ACCEPT="application/json")
        self.assertEqual(too_big.status_code, 422)
        with self.settings(MAX_IMAGE_PIXELS=100 * 100):
            self.assertEqual(client.post(f"/islem/{data['id']}/medya/", {"version": version, "file": image_file()}, HTTP_ACCEPT="application/json").status_code, 422)
        for index in range(10):
            response = client.post(f"/islem/{data['id']}/medya/", {"version": version, "file": image_file(f"f{index}.jpg", size=(60, 40))}, HTTP_ACCEPT="application/json")
            self.assertEqual(response.status_code, 202)
            version = response.json()["data"]["version"]
        eleventh = client.post(f"/islem/{data['id']}/medya/", {"version": version, "file": image_file("f11.jpg", size=(60, 40))}, HTTP_ACCEPT="application/json")
        self.assertEqual(eleventh.status_code, 422)

    def test_sira_degistirme_ve_kapak(self):
        owner = self.users["satici"]
        s1 = self.listing("S1")
        first, second = list(Media.objects.filter(listing=s1).order_by("position"))
        client = client_for(owner)
        response = post_json(client, f"/islem/{s1.pk}/medya-duzenle/", {"version": s1.version, "media_ids": [str(second.pk), str(first.pk)]})
        self.assertEqual([row["id"] for row in response.json()["data"]], [str(second.pk), str(first.pk)])
        listing = selectors.decorate([selectors.get_owned(s1.pk, owner)])[0]
        self.assertEqual(listing.cover.pk, second.pk)  # ilk fotoğraf kapak
        self.assertEqual(listing.status, DRAFT)  # medya değişikliği de yeniden onay ister

    def test_video_araligi_istegi(self):
        s4 = self.listing("S4")
        video = Media.objects.get(listing=s4, kind="video")
        response = Client().get(video.url("video"), HTTP_RANGE="bytes=0-99")
        self.assertEqual((response.status_code, len(response.content)), (206, 100))
        self.assertTrue(response["Content-Range"].startswith("bytes 0-99/"))
        self.assertEqual(Client().get(video.url("poster")).status_code, 200)
        self.assertEqual(Client().get(video.url("480")).status_code, 404)

    def test_komut_satirina_kullanici_metni_gitmez(self):
        client = client_for(make_user("kurnaz"))
        data = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step()}).json()["data"]
        upload = image_file("; rm -rf $(HOME) `id`.jpg")
        response = client.post(f"/islem/{data['id']}/medya/", {"version": data["version"], "file": upload}, HTTP_ACCEPT="application/json")
        media = Media.objects.get(pk=response.json()["data"]["media_id"])
        for key in (media.private_key, media.source_key):
            self.assertRegex(key, r"^[0-9a-f]{32}$")  # rastgele ad
        store.quarantine_path(media.source_key).write_bytes(b"\0\0\0\x18ftypmp42" + b"\0" * 64)  # video çözücüye kadar gitsin
        with mock.patch("apps.listings.media._run") as run:
            run.return_value = mock.Mock(returncode=1, stdout=b"")
            store.probe_video.__wrapped__ if hasattr(store.probe_video, "__wrapped__") else None
            try:
                store.probe_video(store.quarantine_path(media.source_key))
            except store.MediaRejected:
                pass
        args = run.call_args[0][0]
        self.assertTrue(all("rm -rf" not in str(a) for a in args))
