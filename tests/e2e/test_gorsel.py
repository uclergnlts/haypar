"""Dört ekran genişliğinde görsel kanıt, yatay taşma denetimi ve axe erişilebilirlik denetimi.

Ekran görüntüleri E2E_SHOT_DIR (varsayılan var/ekran-goruntuleri/<tarayıcı>/) altına yazılır.
"""

import os
from pathlib import Path

from axe_playwright_python.sync_playwright import Axe
from django.conf import settings

from apps.listings.models import Listing
from apps.messaging import services as messaging
from apps.messaging.models import Notification
from tests.base import new_uuid

from .base import BROWSER, SIZES, BrowserCase

SHOT_DIR = Path(os.environ.get("E2E_SHOT_DIR") or Path(settings.BASE_DIR) / "var" / "ekran-goruntuleri") / BROWSER


class Gorsel(BrowserCase):
    def _prepare(self):
        buyer, seller = self.users["alici"], self.users["satici"]
        s1 = self.listing("S1")
        thread, _, _ = messaging.start(buyer, s1.pk, "Merhaba, cumartesi sürüyü görmeye gelebilir miyim?", new_uuid())
        messaging.post(seller, thread.pk, "Olur, öğleden sonra işletmedeyim. Hayvanları yerinde görebilirsiniz.", new_uuid())
        messaging.post(buyer, thread.pk, "Teşekkürler, saat üç gibi oradayım.", new_uuid())
        Notification.objects.create(user=seller, type="match", object_id=s1.pk, event_key="gorsel-uzun")
        draft = self.listing("S3")
        Listing.objects.filter(pk=draft.pk).update(status="draft")
        public = [
            ("ana-sayfa", "/"),
            ("sonuc", "/ilanlar/?species=sheep&province=06&max_price=2500000"),
            ("sonuc-bos", "/ilanlar/?species=quail&province=06"),
            ("detay", s1.get_absolute_url()),
            ("talepler", "/talepler/"),
            ("talep-detay", self.listing("T1").get_absolute_url()),
            ("giris", "/giris/"),
            ("kayit", "/kayit/"),
            ("kiyasla", "/kiyasla/"),
            ("guvenlik", "/guvenlik/"),
        ]
        seller_pages = [
            ("form-1-hayvan", "/ilan-ver/?tur=sale"),
            ("form-2-fiyat", draft.edit_url + "?adim=2"),
            ("form-3-anlatim", draft.edit_url + "?adim=3"),
            ("form-4-kontrol", draft.edit_url + "?adim=4"),
            ("ilanlarim", "/hesabim/ilanlar/"),
            ("hesabim", "/hesabim/"),
            ("sohbet", f"/mesajlar/{thread.pk}/"),
            ("mesajlar", "/mesajlar/"),
            ("bildirimler", "/bildirimler/"),
        ]
        staff = [("yonetim", "/yonetim/"), ("yonetim-inceleme", f"/yonetim/ilan/{self.listing('S2').pk}/"), ("yonetim-gecmis", "/yonetim/?sekme=gecmis"), ("yonetim-olcum", "/yonetim/?sekme=olcum")]
        return public, seller_pages, staff

    def test_t_g01_dort_genislikte_gorsel_ve_tasma(self):
        public, seller_pages, staff = self._prepare()
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        problems = []
        for size in SIZES:
            groups = [(self.open(size), public), (self.member(self.users["satici"], size), seller_pages)]
            if size in ("390", "1440"):
                groups.append((self.member(self.users["yonetici"], size), staff))
            for page, items in groups:
                for name, path in items:
                    response = page.goto(self.url(path))
                    if response.status != 200:
                        problems.append(f"{name}@{size}: HTTP {response.status}")
                        continue
                    page.wait_for_load_state("networkidle")
                    widths = page.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
                    if widths[0] > widths[1] + 1:
                        wide = page.evaluate(
                            """() => [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > window.innerWidth + 1)
                                .slice(0, 4).map(e => e.tagName + '.' + e.className + ':' + Math.round(e.getBoundingClientRect().right))"""
                        )
                        problems.append(f"{name}@{size}: yatay taşma {widths} {wide}")
                    split = page.evaluate(
                        """() => [...document.querySelectorAll('.btn')].flatMap(b => [...b.childNodes]).filter(n => n.nodeType === 3)
                            .flatMap(n => [...n.textContent.matchAll(/\\S+/g)].filter(m => {
                                const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
                                return new Set([...r.getClientRects()].filter(x => x.width > 1).map(x => Math.round(x.top))).size > 1;
                            }).map(m => m[0]))"""
                    )
                    if split:
                        problems.append(f"{name}@{size}: düğmede kelime bölündü {split[:3]}")
                    broken = page.evaluate("[...document.images].filter(i => i.complete && !i.naturalWidth && i.loading !== 'lazy').map(i => i.src)")
                    if broken:
                        problems.append(f"{name}@{size}: yüklenmeyen görsel {broken[:2]}")
                    page.screenshot(path=str(SHOT_DIR / f"{name}-{size}.png"), full_page=True)
        self.assertEqual(problems, [])

    def test_t_g02_erisilebilirlik_denetimi(self):
        public, seller_pages, staff = self._prepare()
        axe = Axe()
        found = []
        checked = 0
        for size in ("390", "1440"):
            groups = [(self.open(size), public), (self.member(self.users["satici"], size), seller_pages), (self.member(self.users["yonetici"], size), staff)]
            for page, items in groups:
                for name, path in items:
                    page.goto(self.url(path))
                    page.wait_for_load_state("networkidle")
                    if name == "sonuc" and size == "390":
                        page.click("[data-drawer-open]")  # açık çekmece de denetlenir
                    result = axe.run(page)
                    checked += 1
                    for violation in result.response["violations"]:
                        if violation["impact"] in ("serious", "critical"):
                            targets = [" ".join(node["target"]) for node in violation["nodes"][:3]]
                            found.append(f"{name}@{size}: {violation['id']} ({violation['impact']}) {targets}")
        print(f"\naxe: {checked} sayfa görünümü denetlendi, ciddi ya da kritik bulgu: {len(found)}")
        self.assertEqual(found, [])
