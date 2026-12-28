from datetime import timedelta
from unittest import mock

from django.core import mail
from django.test import Client
from django.utils import timezone

from apps.core.errors import Conflict, FieldErrors, Forbidden, NotFound, RateLimited
from apps.insights.services import enqueue
from apps.listings import services as listing_services
from apps.listings.models import Match
from apps.messaging import services
from apps.messaging.models import Message, Notification, Thread
from tests.base import DemoTestCase, client_for, get_json, make_user, new_uuid, post_json, run_jobs


class ThreadTests(DemoTestCase):
    def _start(self, user=None, code="S1", body="Merhaba, hayvanlar hâlâ satılık mı?"):
        return services.start(user or self.users["alici"], self.listing(code).pk, body, new_uuid())

    def test_kendi_ilanina_ve_dogrulanmamis_uyeye_kapali(self):
        with self.assertRaises(FieldErrors) as caught:
            self._start(self.users["satici"])
        self.assertEqual(caught.exception.code, "self_message")
        with self.assertRaises(Forbidden):
            self._start(make_user("yeni", verified=False))
        self.assertEqual(Thread.objects.count(), 0)

    def test_ilan_ve_alici_basina_tek_konusma(self):
        first, _, created = self._start()
        second, _, created_again = self._start(body="İkinci mesajım da aynı konuşmaya düşer.")
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first.pk, second.pk)
        other, _, _ = self._start(self.users["komsu"])
        self.assertNotEqual(first.pk, other.pk)

    def test_bos_uzun_ve_html_mesaj(self):
        for body in ("", "   \n ", "x" * 1501):
            with self.assertRaises(FieldErrors):
                self._start(body=body)
        thread, message, _ = self._start(body="<b>kalın</b> <script>alert(1)</script> yazı")
        page = client_for(self.users["satici"]).get(f"/mesajlar/{thread.pk}/")
        self.assertNotContains(page, "<script>alert(1)</script>")
        self.assertContains(page, "&lt;script&gt;")  # metin kaçışlanarak gösterilir

    def test_taraf_olmayan_konusmayi_goremez(self):
        thread, message, _ = self._start()
        stranger = client_for(self.users["komsu"])
        self.assertEqual(stranger.get(f"/mesajlar/{thread.pk}/").status_code, 404)
        self.assertEqual(post_json(stranger, f"/mesajlar/{thread.pk}/", {"body": "sızma", "client_uuid": new_uuid()}).status_code, 404)
        self.assertEqual(post_json(stranger, f"/mesajlar/{thread.pk}/oku/", {"through_id": str(message.pk)}).status_code, 404)
        self.assertEqual(Client().get(f"/mesajlar/{thread.pk}/").status_code, 302)

    def test_okundu_yalniz_karsi_tarafin_mesajlarini_isaretler(self):
        buyer, seller = self.users["alici"], self.users["satici"]
        thread, first, _ = self._start()
        second, _ = services.post(buyer, thread.pk, "Yarın gelebilirim.", new_uuid())
        reply, _ = services.post(seller, thread.pk, "Olur, bekliyorum.", new_uuid())
        self.assertEqual(services.mark_read(seller, thread.pk, first.pk), 1)  # yalnız ilk mesaja kadar
        self.assertIsNone(Message.objects.get(pk=second.pk).read_at)
        self.assertEqual(services.mark_read(seller, thread.pk, reply.pk), 1)
        self.assertIsNone(Message.objects.get(pk=reply.pk).read_at)  # kendi mesajı okundu olmaz
        with self.assertRaises(NotFound):
            services.mark_read(seller, thread.pk, thread.pk)

    def test_bildirim_konusma_basina_tek_ve_yeniden_acilir(self):
        buyer, seller = self.users["alici"], self.users["satici"]
        thread, first, _ = self._start()
        services.post(buyer, thread.pk, "İkinci mesaj", new_uuid())
        rows = Notification.objects.filter(user=seller, event_key=f"thread:{thread.pk}")
        self.assertEqual(rows.count(), 1)
        opened = client_for(seller).get(f"/bildirimler/{rows.get().pk}/ac/")
        self.assertEqual(opened["Location"], f"/mesajlar/{thread.pk}/")
        self.assertIsNotNone(rows.get().read_at)
        services.post(buyer, thread.pk, "Üçüncü mesaj", new_uuid())
        self.assertEqual(rows.count(), 1)
        self.assertIsNone(rows.get().read_at)  # aynı bildirim yeniden okunmamış olur

    def test_ilan_kapaninca_konusma_salt_okunur(self):
        buyer, seller = self.users["alici"], self.users["satici"]
        thread, _, _ = self._start()
        s1 = self.listing("S1")
        listing_services.change_status(seller, s1.pk, s1.version, "sold")
        with self.assertRaises(Conflict) as caught:
            services.post(buyer, thread.pk, "Hâlâ duruyor mu?", new_uuid())
        self.assertEqual(caught.exception.code, "thread_readonly")
        page = client_for(buyer).get(f"/mesajlar/{thread.pk}/")
        self.assertContains(page, "Merhaba, hayvanlar hâlâ satılık mı?")  # geçmiş okunur kalır
        self.assertNotContains(page, 'name="body"')
        meta = get_json(client_for(buyer), f"/mesajlar/{thread.pk}/").json()["meta"]
        self.assertTrue(meta["readonly"])

    def test_engel_iki_yonlu_ve_eslesmeyi_siler(self):
        buyer, seller = self.users["alici"], self.users["satici"]
        thread, _, _ = self._start()
        self.assertTrue(Match.objects.filter(want__owner=buyer, sale__owner=seller).exists())
        services.set_block(seller, buyer.pk, True)
        self.assertFalse(Match.objects.filter(want__owner=buyer, sale__owner=seller).exists())
        for user in (buyer, seller):
            with self.assertRaises(Conflict):
                services.post(user, thread.pk, "Ulaşabilir miyim?", new_uuid())
        with self.assertRaises(Forbidden):
            self._start(code="F2")  # engelleyenin başka ilanına da yazılamaz
        with self.assertRaises(FieldErrors):
            services.set_block(seller, seller.pk, True)
        services.set_block(seller, buyer.pk, False)
        services.post(buyer, thread.pk, "Engel kalkınca yazılabilir.", new_uuid())

    def test_dakikada_otuz_mesaj_siniri(self):
        buyer = self.users["alici"]
        thread, _, _ = self._start()
        with self.settings(RATE_LIMITS={"message": (4, 60), "new_thread": (20, 86400)}):
            services.post(buyer, thread.pk, "bir", new_uuid())
            services.post(buyer, thread.pk, "iki", new_uuid())
            services.post(buyer, thread.pk, "üç", new_uuid())
            with self.assertRaises(RateLimited):
                services.post(buyer, thread.pk, "dört", new_uuid())
        response = None
        with self.settings(RATE_LIMITS={"message": (0, 60), "new_thread": (20, 86400)}):
            response = post_json(client_for(buyer), f"/mesajlar/{thread.pk}/", {"body": "beş", "client_uuid": new_uuid()})
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response.headers)

    def test_gunluk_yeni_konusma_siniri(self):
        with self.settings(RATE_LIMITS={"message": (30, 60), "new_thread": (1, 86400)}):
            self._start(code="S1")
            with self.assertRaises(RateLimited):
                self._start(code="S2")
            self._start(code="S1", body="Var olan konuşma sınırdan etkilenmez.")
        self.assertEqual(Thread.objects.count(), 1)  # sınıra takılan istek yarım kayıt bırakmaz

    def test_sayfalama_after_ve_before(self):
        buyer = self.users["alici"]
        thread, first, _ = self._start()
        sent = [first] + [services.post(buyer, thread.pk, f"mesaj {i}", new_uuid())[0] for i in range(4)]
        client = client_for(buyer)
        after = get_json(client, f"/mesajlar/{thread.pk}/", {"after_id": str(sent[2].pk)}).json()["data"]
        self.assertEqual([m["id"] for m in after], [str(sent[3].pk), str(sent[4].pk)])
        before = get_json(client, f"/mesajlar/{thread.pk}/", {"before_id": str(sent[2].pk)}).json()["data"]
        self.assertEqual([m["id"] for m in before], [str(sent[0].pk), str(sent[1].pk)])
        self.assertEqual(get_json(client, f"/mesajlar/{thread.pk}/", {"after_id": "bozuk"}).status_code, 400)

    def test_gelen_kutusu_okunmamis_sayar(self):
        thread, _, _ = self._start()
        rows = get_json(client_for(self.users["satici"]), "/mesajlar/").json()["data"]
        self.assertEqual([(r["id"], r["unread"]) for r in rows], [(str(thread.pk), 1)])
        self.assertContains(client_for(self.users["satici"]).get("/"), "Mesajlar")

    def test_teklif_yalniz_uygun_ve_kendi_ilaniyla(self):
        seller, neighbour = self.users["satici"], self.users["komsu"]
        t1 = self.listing("T1")
        with self.assertRaises(FieldErrors):
            services.start(seller, t1.pk, "Teklifim var", new_uuid())  # ilan seçilmeden olmaz
        with self.assertRaises(FieldErrors):
            services.start(seller, t1.pk, "Teklifim var", new_uuid(), self.listing("S4").pk)  # talebe uymuyor
        with self.assertRaises(FieldErrors):
            services.start(neighbour, t1.pk, "Teklifim var", new_uuid(), self.listing("S1").pk)  # başkasının ilanı
        thread, _, created = services.start(seller, t1.pk, "Sürüm talebine uyuyor.", new_uuid(), self.listing("S1").pk)
        self.assertTrue(created)
        self.assertEqual(thread.offer_listing_id, self.listing("S1").pk)
        self.assertEqual(Notification.objects.get(user=self.users["alici"], event_key=f"thread:{thread.pk}").type, "offer")


class DigestTests(DemoTestCase):
    def _old_notification(self, user):
        row = services.notify(user, "message", user.pk, f"test:{user.pk}")
        Notification.objects.filter(pk=row.pk).update(created_at=timezone.now() - timedelta(minutes=2))
        return row

    def test_tercih_acik_gercek_uyeye_tek_eposta(self):
        real, quiet = make_user("gercek"), make_user("sessiz")
        quiet.notify_email = False
        quiet.save()
        rows = [self._old_notification(u) for u in (real, quiet, self.users["alici"])]
        enqueue("mail.digest", "digest-test-1")
        run_jobs()
        self.assertEqual([m.to for m in mail.outbox], [[real.email]])  # demo ve tercihi kapalı üyeye gitmez
        self.assertIn("/bildirimler/", mail.outbox[0].body)
        self.assertNotIn("Merhaba, hayvanlar", mail.outbox[0].body)  # mesaj içeriği e-postaya konmaz
        enqueue("mail.digest", "digest-test-2")
        run_jobs()
        self.assertEqual(len(mail.outbox), 1)  # aynı bildirim ikinci kez gönderilmez
        self.assertTrue(all(Notification.objects.get(pk=r.pk).emailed_at for r in rows))

    def test_eposta_hatasi_gizlenmez_ve_yeniden_denenir(self):
        from apps.insights.models import Job

        real = make_user("hatali")
        row = self._old_notification(real)
        job = enqueue("mail.digest", "digest-test-fail")
        with mock.patch("apps.messaging.jobs.send_mail", side_effect=OSError("smtp kapalı")):
            run_jobs()
        job.refresh_from_db()
        self.assertEqual((job.state, job.attempts, job.error_code), ("queued", 1, "RuntimeError"))
        self.assertIsNone(Notification.objects.get(pk=row.pk).emailed_at)
        Job.objects.filter(pk=job.pk).update(run_at=timezone.now())
        run_jobs()
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(Job.objects.get(pk=job.pk).state, "done")
