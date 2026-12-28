from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.insights import selectors, services
from apps.insights.models import Event, Heartbeat, Job, RateCounter
from apps.messaging.models import Notification
from tests.base import DemoTestCase, make_user

CALLS = []


@services.handler("test.ok")
def _ok(payload):
    CALLS.append(payload)


@services.handler("test.fail")
def _fail(payload):
    raise ValueError("gizli ayrıntı parola=1234")


class JobTests(TestCase):
    def setUp(self):
        CALLS.clear()

    def test_ayni_anahtar_tek_is(self):
        first = services.enqueue("test.ok", "anahtar-1", {"n": 1})
        second = services.enqueue("test.ok", "anahtar-1", {"n": 2})
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(services.run_due(), 1)
        self.assertEqual(CALLS, [{"n": 1}])
        self.assertEqual(Job.objects.get(pk=first.pk).state, "done")
        self.assertEqual(services.run_due(), 0)  # biten iş yeniden çalışmaz

    def test_ileri_tarihli_is_beklemede_kalir(self):
        services.enqueue("test.ok", "gelecek", run_at=timezone.now() + timedelta(minutes=5))
        self.assertEqual(services.run_due(), 0)
        self.assertEqual(services.run_due(now=timezone.now() + timedelta(minutes=6)), 1)

    def test_uc_yeniden_deneme_sonra_kalici_hata_ve_yonetici_uyarisi(self):
        admin = make_user("sistemyonetici", role="admin")
        job = services.enqueue("test.fail", "hatali-is")
        expected_delays = [1, 5, 30]
        for attempt, minutes in enumerate(expected_delays, start=1):
            before = timezone.now()
            self.assertTrue(services.run_one(now=timezone.now() + timedelta(days=1)))
            job.refresh_from_db()
            self.assertEqual((job.state, job.attempts, job.error_code), ("queued", attempt, "ValueError"))
            self.assertAlmostEqual((job.run_at - before).total_seconds(), minutes * 60, delta=5)
        services.run_one(now=timezone.now() + timedelta(days=1))
        job.refresh_from_db()
        self.assertEqual((job.state, job.attempts), ("failed", 4))
        self.assertNotIn("parola", job.error_code)  # hata ayrıntısı kayda yazılmaz
        self.assertTrue(Notification.objects.filter(user=admin, type="system", event_key=f"job-failed:{job.pk}").exists())
        self.assertFalse(services.run_one(now=timezone.now() + timedelta(days=2)))  # failed iş kendiliğinden dönmez
        self.assertIn("1 iş kalıcı olarak başarısız.", services.operational_warnings())

    def test_bilinmeyen_tur_kuyrugu_durdurmaz(self):
        services.enqueue("yok.boyle", "bilinmeyen")
        services.enqueue("test.ok", "sonraki", {"n": 3})
        self.assertEqual(services.run_due(), 2)
        self.assertEqual(CALLS, [{"n": 3}])
        self.assertEqual(Job.objects.get(event_key="bilinmeyen").error_code, "LookupError")

    def test_suresi_dolan_kira_geri_alinir(self):
        job = services.enqueue("test.ok", "yarim-kalan", {"n": 4})
        now = timezone.now()
        Job.objects.filter(pk=job.pk).update(state="running", attempts=1, lease_until=now + timedelta(minutes=9))
        self.assertFalse(services.run_one(now=now))  # kira sürerken dokunulmaz
        self.assertTrue(services.run_one(now=now + timedelta(minutes=10)))
        job.refresh_from_db()
        self.assertEqual((job.state, job.attempts), ("done", 2))
        self.assertEqual(CALLS, [{"n": 4}])

    def test_periyodik_isler_ve_kalp_atisi(self):
        now = timezone.now()
        services.schedule_periodic(now)
        services.schedule_periodic(now)
        self.assertEqual(Job.objects.filter(kind__startswith="tick.").count(), 2)
        self.assertFalse(services.worker_alive())
        services.beat()
        self.assertTrue(services.worker_alive())
        Heartbeat.objects.update(at=now - timedelta(minutes=3))
        self.assertFalse(services.worker_alive())
        self.assertIn("Worker son 2 dakikadır kalp atışı göndermedi.", services.operational_warnings())

    def test_saatlik_is_eski_kayitlari_temizler(self):
        old = services.enqueue("test.ok", "eski-is")
        Job.objects.filter(pk=old.pk).update(state="done", updated_at=timezone.now() - timedelta(days=8))
        RateCounter.objects.create(key="login:ip:1", window_start=int(timezone.now().timestamp()) - 3 * 86400, count=4)
        services.beat()
        services.enqueue("tick.hour", "saat-testi")
        services.run_due()
        self.assertFalse(Job.objects.filter(pk=old.pk).exists())
        self.assertFalse(RateCounter.objects.exists())
        self.assertTrue(Job.objects.filter(kind="listings.expire").exists())
        self.assertTrue(Job.objects.filter(kind="accounts.retention").exists())

    def test_worker_komutu_tek_tur(self):
        services.enqueue("test.ok", "komut", {"n": 5})
        with mock.patch("apps.insights.management.commands.worker.close_old_connections"):
            call_command("worker", "--once", stdout=StringIO())
        self.assertEqual(CALLS, [{"n": 5}])
        self.assertTrue(services.worker_alive())


class HealthTests(TestCase):
    def test_live_ve_ready(self):
        self.assertEqual(self.client.get("/health/live").status_code, 200)
        not_ready = self.client.get("/health/ready")
        self.assertEqual(not_ready.status_code, 503)
        self.assertNotIn("Traceback", not_ready.content.decode())
        services.beat()
        ready = self.client.get("/health/ready")
        self.assertEqual(ready.status_code, 200)
        self.assertNotIn("version", ready.content.decode().lower())  # iç ayrıntı sızmaz


class MetricTests(DemoTestCase):
    def test_demo_olaylari_pilot_olcumune_girmez(self):
        from apps.listings.models import Listing

        now = timezone.now()
        before = selectors.pilot_metrics(now)
        services.record_event("listing_view", self.listing("S1"), self.users["alici"])
        services.record_event("thread_started", self.listing("S1"), self.users["alici"])
        self.assertEqual(selectors.pilot_metrics(now), before)
        self.assertTrue(Event.objects.filter(name="listing_view", demo=True).exists())
        out = StringIO()
        call_command("metrics", stdout=out)
        self.assertIn("active_listings: 0", out.getvalue())
        self.assertFalse(Listing.objects.filter(is_demo=False).exists())
