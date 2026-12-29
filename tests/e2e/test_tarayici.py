"""Gerçek tarayıcı akışları. Kimlikler 31-Kabul satırlarıyla eşleşir (T-Kxx) ya da tarayıcıya özel denemelerdir (T-Bxx)."""

import re
import tempfile
from pathlib import Path

from django.core import mail
from playwright.sync_api import expect

from apps.accounts.models import User
from apps.listings.models import ACTIVE, PENDING, SOLD, Listing, Media
from apps.messaging.models import Message, Thread
from tests.base import PASSWORD, image_bytes, make_user, run_jobs

from .base import BrowserCase


def photo(name="suru.jpg", color=(150, 170, 110)):
    path = Path(tempfile.mkdtemp(prefix="haypar-e2e-")) / name
    path.write_bytes(image_bytes(size=(1200, 900), color=color))
    return str(path)


class Hesap(BrowserCase):
    def test_t_k02_kayit_dogrulama_ve_token_tekrari(self):
        page = self.open("390")
        page.goto(self.url("/kayit/"))
        page.fill("#id_display_name", "Elif Yeni")
        page.fill("#id_email", "elif.yeni@example.test")
        page.fill("#id_password", PASSWORD)
        page.click("main form button")
        expect(page.locator("h1")).to_have_text("E-postanı kontrol et")
        self.assertEqual(len(mail.outbox), 1)  # yerel e-posta kutusu
        link = re.search(r"http\S+/dogrula/\S+", mail.outbox[0].body).group(0)
        path = "/" + link.split("/", 3)[3]
        page.goto(self.url(path))
        page.click("main form button")
        expect(page.locator(".flash")).to_contain_text("doğrulandı")
        self.assertIsNotNone(User.objects.get(email="elif.yeni@example.test").verified_at)
        again = page.goto(self.url(path))
        self.assertEqual(again.status, 410)  # aynı bağlantı ikinci kez geçmez
        expect(page.locator("main")).to_contain_text("geçersiz")

    def test_t_k20_anonim_taslagi_ve_ozel_sayfayi_acamaz(self):
        s5 = self.listing("S3")
        Listing.objects.filter(pk=s5.pk).update(status="draft")
        page = self.open("390")
        response = page.goto(self.url(s5.get_absolute_url()))
        self.assertEqual(response.status, 404)
        expect(page.locator("main")).not_to_contain_text(s5.title)
        page.goto(self.url("/hesabim/ilanlar/"))
        expect(page).to_have_url(re.compile(r"/giris/\?next=/hesabim/ilanlar/"))
        self.assertEqual(page.goto(self.url(s5.edit_url)).url.split("?")[0], self.url("/giris/"))

    def test_t_b01_form_hatasi_klavye_ve_odak(self):
        page = self.open("1440")
        page.goto(self.url("/giris/"))
        page.keyboard.press("Tab")
        self.assertEqual(page.evaluate("document.activeElement.className"), "skip")  # ilk durak içeriğe geç bağlantısı
        page.keyboard.press("Enter")
        self.assertEqual(page.evaluate("document.activeElement.id"), "icerik")
        page.focus("#id_email")
        page.keyboard.type("alici@")
        page.keyboard.press("Tab")
        page.keyboard.type("yanlis")
        page.keyboard.press("Enter")  # form klavyeyle gönderilir
        summary = page.locator("[data-error-summary]")
        expect(summary).to_be_visible()
        expect(summary).to_be_focused()
        expect(page.locator("#id_email")).to_have_attribute("aria-invalid", "true")
        expect(page.locator("#id_email")).to_have_value("alici@")  # yazılan korunur
        described = page.get_attribute("#id_email", "aria-describedby")
        expect(page.locator(f"#{described.split()[-1]}")).to_be_visible()
        summary.locator("a").first.click()
        expect(page.locator("#id_email")).to_be_focused()


class Kesif(BrowserCase):
    def test_t_k07_filtrele_yenile_ve_geri_don(self):
        s1, s2 = self.listing("S1"), self.listing("S2")
        page = self.open("390")
        page.goto(self.url("/ilanlar/"))
        opener = page.locator("[data-drawer-open]")
        opener.click()
        drawer = page.locator("#filtreler")
        expect(drawer).to_have_attribute("role", "dialog")
        expect(opener).to_have_attribute("aria-expanded", "true")
        self.assertTrue(page.evaluate("document.querySelector('#filtreler').contains(document.activeElement)"))
        for _ in range(60):  # odak çekmecenin dışına çıkmaz
            page.keyboard.press("Tab")
        self.assertTrue(page.evaluate("document.querySelector('#filtreler').contains(document.activeElement)"))
        page.keyboard.press("Escape")
        expect(drawer).not_to_have_attribute("role", "dialog")
        expect(opener).to_be_focused()  # odak açan düğmeye döner
        expect(opener).to_have_attribute("aria-expanded", "false")

        opener.click()
        with page.expect_navigation():
            page.select_option("#f-species", "sheep")  # tür seçimi ırk listesini yeniler
        page.locator("[data-drawer-open]").click()
        page.select_option("#f-province", "06")
        page.fill("#f-maxp", "25.000")
        button = page.locator("[data-count-button]")
        expect(button).to_have_text(re.compile(r"^\d+ ilanı göster$"))  # canlı sonuç sayısı
        with page.expect_navigation():
            button.click()
        expect(page).to_have_url(re.compile(r"species=sheep.*province=06.*max_price=2500000"))
        expect(page.locator(f'a[href="{s1.get_absolute_url()}"]').first).to_be_visible()
        self.assertEqual(page.locator(f'a[href="{s2.get_absolute_url()}"]').count(), 0)
        expect(page.locator(".chips")).to_contain_text("Ankara")
        self.no_overflow(page)

        filtered = page.url
        page.reload()
        self.assertEqual(page.url, filtered)
        expect(page.locator("#f-species")).to_have_value("sheep")
        expect(page.locator(f'a[href="{s1.get_absolute_url()}"]').first).to_be_visible()

        page.locator(f'h3 a[href="{s1.get_absolute_url()}"]').click()
        expect(page.locator("h1")).to_have_text(s1.title)
        expect(page.locator("#kiyas + p, section[aria-labelledby=kiyas]").first).to_contain_text("24.000 TL/baş")
        page.locator("[data-back]").click()  # geri: filtreler korunur
        expect(page).to_have_url(filtered)

    def test_t_b02_javascript_kapaliyken_arama_ve_form(self):
        seller = self.users["satici"]
        page = self.member(seller, "390", java_script_enabled=False)
        page.goto(self.url("/ilanlar/"))
        page.select_option("#f-species", "sheep")
        page.select_option("#f-province", "06")
        page.fill("#f-maxp", "25000")
        page.click("[data-count-button]")
        expect(page.locator(f'h3 a[href="{self.listing("S1").get_absolute_url()}"]')).to_be_visible()
        page.select_option("#sort", "price_asc")
        page.click(".sort-form button")
        expect(page).to_have_url(re.compile("sort=price_asc"))
        s5 = self.listing("S3")
        Listing.objects.filter(pk=s5.pk).update(status="draft")
        page.goto(self.url(s5.edit_url + "?adim=3"))
        page.set_input_files("#dosya", photo())
        page.click("[data-upload-form] button")  # betik yokken düz form yüklemesi
        expect(page.locator(".media-item")).to_have_count(2)
        self.assertEqual(Media.objects.filter(listing=s5).count(), 2)

    def test_t_b03_kiyaslama_ve_paylas(self):
        page = self.open("1440", permissions=["clipboard-read", "clipboard-write"]) if self.browser.browser_type.name == "chromium" else self.open("1440")
        s1 = self.listing("S1")
        page.goto(self.url(s1.get_absolute_url()))
        page.click("text=Karşılaştırmaya ekle")
        expect(page.locator("text=Karşılaştırmadan çıkar").first).to_be_visible()
        page.goto(self.url("/kiyasla/"))
        expect(page.locator("main")).to_contain_text(s1.title)
        page.goto(self.url(s1.get_absolute_url()))
        page.click("[data-share]")
        expect(page.locator("[data-share-status]")).to_contain_text(re.compile("Bağlantı kopyalan"))
        thumbs = page.locator("[data-gallery-thumb]")
        thumbs.nth(1).click()
        expect(thumbs.nth(1)).to_have_attribute("aria-current", "true")


class Satis(BrowserCase):
    def _fill_animal(self, page):
        page.select_option("#id_species", "sheep")
        page.select_option("#id_breed", "merinos")
        page.select_option("#id_purpose", "breeding")
        page.select_option("#id_sex", "female")
        page.fill("#id_qty", "12")
        page.fill("#id_age_min", "12")
        page.fill("#id_age_max", "15")
        page.select_option("#id_age_unit", "month")

    def test_t_k04_alan_hatalari_tarayicida(self):
        page = self.member(make_user("hatali"), "390")
        page.goto(self.url("/ilan-ver/?tur=sale"))
        self._fill_animal(page)
        page.fill("#id_age_min", "20")  # ters yaş
        page.click("main form button.btn-primary")
        expect(page.locator("[data-error-summary]")).to_be_focused()
        expect(page.locator("#id_age_max")).to_have_attribute("aria-invalid", "true")
        expect(page.locator("#id_qty")).to_have_value("12")
        page.fill("#id_age_min", "12")
        page.click("main form button.btn-primary")
        expect(page.locator("[aria-current=step]")).to_contain_text("2.")
        page.check("input[name=sale_mode][value=bulk]")
        page.check("input[name=price_mode][value=total]")
        page.fill("#id_amount", "-5")
        page.select_option("#id_province", "06")
        page.select_option("#id_district", str(self.district("polatli").pk))
        page.click("main form button.btn-primary")
        expect(page.locator("#id_amount")).to_have_attribute("aria-invalid", "true")
        self.assertFalse(Listing.objects.filter(owner__email="hatali@example.test", status=PENDING).exists())
        self.no_overflow(page)

    def test_t_k18_iki_tarayicida_bastan_sona(self):
        """01 senaryosu: satıcı ilan verir, bağımsız moderatör onaylar, alıcı bulur ve yazışır, satıcı kapatır."""
        seller, buyer, mod = make_user("mehmet"), self.users["alici"], self.users["denetci"]
        sp = self.member(seller, "390")
        sp.goto(self.url("/ilan-ver/"))
        sp.click("text=Satıyorum")
        self._fill_animal(sp)
        sp.click("main form button.btn-primary")
        expect(sp.locator("[aria-current=step]")).to_contain_text("2.")
        sp.check("input[name=sale_mode][value=bulk]")
        sp.check("input[name=price_mode][value=total]")
        sp.fill("#id_amount", "276.000")
        expect(sp.locator("[data-price-preview]")).to_contain_text("23.000 TL/baş")  # anlık birim fiyat
        sp.select_option("#id_province", "06")
        sp.select_option("#id_district", str(self.district("polatli").pk))
        sp.click("main form button.btn-primary")
        expect(sp.locator("[aria-current=step]")).to_contain_text("3.")
        sp.click("[data-use-suggestion]")
        expect(sp.locator("#id_title")).to_have_value(re.compile("Polatlı’da 12 baş"))
        sp.fill("#id_title", "Polatlı’da 12 baş Merinos, tek sürü")
        sp.fill("#id_description", "Aynı sürüden 12 baş damızlık Merinos. Hayvanları işletmede görebilirsiniz.")
        sp.set_input_files("#dosya", [photo("bir.jpg"), photo("iki.jpg", (90, 120, 160))])
        expect(sp.locator("[data-media-list] .media-item")).to_have_count(2)
        run_jobs()  # worker fotoğrafları işler
        expect(sp.locator("[data-media-list] img")).to_have_count(2)
        listing = Listing.objects.get(owner=seller)

        # K03: üçüncü adımda bırak, yeniden gir
        sp.goto(self.url("/hesabim/ilanlar/?sekme=taslak"))
        sp.click("text=Devam et")
        expect(sp.locator("[aria-current=step]")).to_contain_text("3.")
        expect(sp.locator("#id_title")).to_have_value("")  # kaydedilmeyen başlık yok, kaydedilen adımlar duruyor
        expect(sp.locator(".media-item")).to_have_count(2)
        sp.fill("#id_title", "Polatlı’da 12 baş Merinos, tek sürü")
        sp.fill("#id_description", "Aynı sürüden 12 baş damızlık Merinos. Hayvanları işletmede görebilirsiniz.")
        sp.click("button[form=anlatim-form]")
        expect(sp.locator("[aria-current=step]")).to_contain_text("4.")
        expect(sp.locator("main")).to_contain_text("iki yüz yetmiş altı bin")  # tutar yazıyla
        sp.click("text=İncelemeye gönder")
        expect(sp.locator("[data-error-summary]")).to_be_visible()  # beyan kutuları zorunlu
        sp.check("#alan-accepted_info")
        sp.check("#alan-accepted_rules")
        sp.click("text=İncelemeye gönder")
        expect(sp.locator("h1")).to_have_text("İlanın inceleniyor")
        listing.refresh_from_db()
        self.assertEqual(listing.status, PENDING)

        anon = self.open("390")
        self.assertEqual(anon.goto(self.url(listing.get_absolute_url())).status, 404)  # onaysız ilan görünmez

        mp = self.member(mod, "1440")
        mp.click(f'a[href="/yonetim/ilan/{listing.pk}/"]')
        expect(mp.locator("h1")).to_have_text(listing.title)
        mp.click("button[value=approve]")
        expect(mp.locator(".flash")).to_contain_text("Yayında")
        listing.refresh_from_db()
        self.assertEqual(listing.status, ACTIVE)
        run_jobs()

        bp = self.member(buyer, "390")
        bp.goto(self.url("/ilanlar/?species=sheep&province=06&max_price=2500000"))
        card = bp.locator("article.card", has=bp.locator(f'a[href="{listing.get_absolute_url()}"]'))
        expect(card).to_contain_text("23.000 TL/baş")
        card.locator("[data-fav] button").click()
        expect(card.locator("[data-fav] button")).to_have_attribute("aria-pressed", "true")
        card.locator("h3 a").click()
        expect(bp.locator("main")).to_contain_text("Yalnız toplu satılır")
        expect(bp.locator(".action-bar")).to_be_visible()
        bp.fill("#body", "Merhaba, cumartesi sürüyü görmeye gelebilir miyim?")
        bp.click("#mesaj form button")
        expect(bp).to_have_url(re.compile(r"/mesajlar/[0-9a-f-]+/$"))
        expect(bp.locator(".msg-mine")).to_have_count(1)

        sp.goto(self.url("/mesajlar/"))
        expect(sp.locator(".chat-list .count")).to_contain_text("1")
        sp.click(".chat-list a")
        expect(sp.locator(".msg-theirs .msg-body")).to_have_text("Merhaba, cumartesi sürüyü görmeye gelebilir miyim?")
        sp.fill("#chat-body", "Olur, öğleden sonra bekliyorum.")
        sp.click("[data-chat-form] button")
        expect(sp.locator(".msg-mine")).to_have_count(1)
        expect(sp.locator("#chat-body")).to_have_value("")
        expect(bp.locator(".msg-theirs .msg-body")).to_have_text("Olur, öğleden sonra bekliyorum.", timeout=20000)  # yenilemeden gelir

        sp.goto(self.url("/hesabim/ilanlar/?sekme=yayinda"))
        sp.click("text=Satıldı")
        sp.click("text=Evet")
        listing.refresh_from_db()
        self.assertEqual(listing.status, SOLD)
        self.assertEqual(anon.goto(self.url(listing.get_absolute_url())).status, 410)
        bp.reload()
        expect(bp.locator("[data-chat-readonly]")).to_be_visible()
        self.assertEqual(bp.locator("#chat-body").count(), 0)
        bp.goto(self.url("/favoriler/"))
        expect(bp.locator(".fav-wrap")).to_contain_text("Artık yayında değil")
        bp.goto(self.url("/ilanlar/?species=sheep&province=06"))
        self.assertEqual(bp.locator(f'a[href="{listing.get_absolute_url()}"]').count(), 0)


class Mesaj(BrowserCase):
    def test_t_k10_cift_tik_tek_mesaj_ve_ucuncu_kisi(self):
        buyer = self.users["alici"]
        page = self.member(buyer, "390")
        page.goto(self.url(self.listing("S1").get_absolute_url()))
        page.fill("#body", "Hayvanlar aşılı mı?")
        page.dblclick("#mesaj form button")
        expect(page).to_have_url(re.compile(r"/mesajlar/[0-9a-f-]+/$"))
        self.assertEqual(Message.objects.count(), 1)
        page.fill("#chat-body", "Bir de küpe numaraları var mı?")
        page.dblclick("[data-chat-form] button")
        expect(page.locator(".msg-mine")).to_have_count(2)
        page.wait_for_timeout(500)
        self.assertEqual(Message.objects.count(), 2)
        thread = Thread.objects.get()
        stranger = self.member(self.users["komsu"], "390")
        self.assertEqual(stranger.goto(self.url(f"/mesajlar/{thread.pk}/")).status, 404)
        expect(stranger.locator("main")).not_to_contain_text("Hayvanlar aşılı mı?")
        self.no_overflow(page)

    def test_t_k19_gecersiz_ve_gecerli_teklif(self):
        t1, s1 = self.listing("T1"), self.listing("S1")
        komsu = self.member(self.users["komsu"], "390")
        komsu.goto(self.url(t1.get_absolute_url()))
        expect(komsu.locator("#mesaj")).to_contain_text("uyan, yayında bir ilanın olmalı")  # S2 talebe uymaz
        self.assertEqual(komsu.locator("#mesaj textarea").count(), 0)
        seller = self.member(self.users["satici"], "390")
        seller.goto(self.url(t1.get_absolute_url()))
        options = seller.locator("#offer option")
        expect(options).to_have_count(1)
        expect(options.first).to_have_text(s1.title)
        seller.fill("#body", "Sürüm talebine uyuyor, 12 baş Merinos.")
        seller.click("#mesaj form button")
        expect(seller.locator(".chat-head")).to_contain_text("Teklif edilen ilan")
        expect(seller.locator(".chat-head")).to_contain_text(s1.title)
        self.assertEqual(Thread.objects.get().offer_listing_id, s1.pk)

    def test_t_b04_ag_kesilince_mesaj_kaybolmaz(self):
        page = self.member(self.users["alici"], "390")
        page.goto(self.url(self.listing("S1").get_absolute_url()))
        page.fill("#body", "İlk mesaj")
        page.click("#mesaj form button")
        expect(page.locator(".msg-mine")).to_have_count(1)
        page.context.set_offline(True)
        expect(page.locator("#offline")).to_be_visible()
        page.fill("#chat-body", "Bağlantı yokken yazdım")
        page.click("[data-chat-form] button")
        expect(page.locator("[data-chat-error]")).to_be_visible()
        expect(page.locator("#chat-body")).to_have_value("Bağlantı yokken yazdım")  # metin silinmez
        self.assertEqual(Message.objects.count(), 1)
        page.context.set_offline(False)
        expect(page.locator("#offline")).to_be_hidden()
        page.click("[data-chat-form] button")
        expect(page.locator(".msg-mine")).to_have_count(2)
        self.assertEqual(Message.objects.count(), 2)  # yeniden denemede tek kayıt
