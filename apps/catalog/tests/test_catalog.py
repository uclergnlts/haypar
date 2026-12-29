from django.test import TestCase

from apps.catalog import seed
from apps.catalog.models import District, Province
from apps.catalog.selectors import clear_cache
from apps.listings.models import Listing
from tests.base import DemoTestCase, animal_step, client_for, make_user, post_json


class DistrictSeedTests(TestCase):
    def test_her_ilin_ilcesi_var(self):
        self.assertEqual(Province.objects.count(), 81)
        self.assertEqual(District.objects.count(), 973)
        self.assertEqual(Province.objects.filter(districts__isnull=True).count(), 0)
        self.assertEqual(District.objects.filter(lat__isnull=False).count(), 0)  # kaynakta koordinat yok

    def test_turkce_buyuk_kucuk_harf(self):
        for code, name in (("06", "Polatlı"), ("18", "Ilgaz"), ("34", "Şişli"), ("55", "19 Mayıs"), ("06", "Şereflikoçhisar"), ("35", "İzmir")):
            exists = District.objects.filter(province__code=code, name=name).exists()
            self.assertEqual(exists, name != "İzmir", (code, name))  # il adı ilçe olarak yok
        self.assertFalse(District.objects.filter(name__regex=r"^[a-zçğıöşü]").exists())

    def test_tekrar_calistirma_cogaltmaz_ve_koordinati_ezmez(self):
        polatli = District.objects.get(province__code="06", name="Polatlı")
        District.objects.filter(pk=polatli.pk).update(lat=39.58, lon=32.15, source_version="elle")
        self.assertEqual(seed.apply_districts(Province, District), 0)
        polatli.refresh_from_db()
        self.assertEqual((polatli.lat, polatli.source_version), (39.58, "elle"))
        self.assertEqual(District.objects.count(), 973)


class DistrictUseTests(DemoTestCase):
    def setUp(self):
        super().setUp()
        clear_cache()

    def test_demo_ilceleri_koordinatini_korur(self):
        self.assertEqual(District.objects.count(), 973)  # demo yeni ilçe eklemez
        self.assertEqual(District.objects.filter(lat__isnull=False).count(), 6)
        self.assertTrue(self.district("polatli").has_coords)

    def test_her_ilde_ilan_verilebilir(self):
        client = client_for(make_user("izmirli"))
        data = post_json(client, "/ilan-ver/", {"kind": "sale", **animal_step()}).json()["data"]
        bornova = District.objects.get(province__code="35", name="Bornova")
        body = {"adim": 2, "version": data["version"], "sale_mode": "bulk", "price_mode": "total", "amount": "240.000", "province": "35", "district": str(bornova.pk)}
        response = post_json(client, f"/hesabim/ilanlar/{data['id']}/duzenle/", body)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Listing.objects.get(pk=data["id"]).district_id, bornova.pk)
        rows = self.client.get("/api/ilceler/", {"province": "35"}, HTTP_ACCEPT="application/json").json()["data"]
        self.assertIn({"id": str(bornova.pk), "name": "Bornova", "has_coords": False}, rows)

    def test_koordinatsiz_ilcede_yaricap_secilemez(self):
        client = client_for(make_user("talepli"))
        data = post_json(client, "/ilan-ver/", {"kind": "want", **animal_step(sex="any", breed="")}).json()["data"]
        edit = f"/hesabim/ilanlar/{data['id']}/duzenle/"
        bornova = District.objects.get(province__code="35", name="Bornova")
        body = {"adim": 2, "version": data["version"], "amount": "25.000", "radius_km": "50", "province": "35", "district": str(bornova.pk)}
        self.assertIn("radius_km", post_json(client, edit, body).json()["error"]["fields"])
        self.assertEqual(post_json(client, edit, {**body, "radius_km": ""}).status_code, 200)
        self.assertEqual(post_json(client, edit, {**body, "version": data["version"] + 1, "province": "06", "district": str(self.district("polatli").pk)}).status_code, 200)

    def test_aramada_koordinatsiz_ilce_aciklanir(self):
        bornova = District.objects.get(province__code="35", name="Bornova")
        page = self.client.get("/ilanlar/", {"province": "35", "district": str(bornova.pk), "radius_km": 50})
        self.assertContains(page, "Bu ilçe için mesafe verisi yok")
        page = self.client.get("/ilanlar/", {"province": "06", "district": str(self.district("polatli").pk), "radius_km": 50})
        self.assertNotContains(page, "Bu ilçe için mesafe verisi yok")
        self.assertContains(page, self.listing("S2").title)
