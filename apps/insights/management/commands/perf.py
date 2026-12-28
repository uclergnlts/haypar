"""Yerel hız ölçümü: sentetik ilan üretir ve ısınmış aramayı ölçer.

Yalnız yerel ve test ortamında çalışır. Üretilen kayıtlar is_demo ile işaretlidir
ve `perf --clean` ile silinir. Sonuç gerçek ölçümdür, hedef değildir.
"""

import json
import platform
import random
import statistics
import time
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Breed, District
from apps.core.text import normalize_tr, slugify_tr
from apps.listings.models import ACTIVE, SALE, Listing

MARK = "perf-"
PATHS = [
    "/ilanlar/?species=sheep&province=06&max_price=2500000",
    "/ilanlar/?q=merinos&sort=price_asc",
    "/ilanlar/?species=cattle&purpose=milk&min_qty=2&page=3",
    "/ilanlar/",
]


class Command(BaseCommand):
    help = "Sentetik ilan üretir (--seed N), aramayı ölçer (--measure URL), temizler (--clean)."

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=int, default=0)
        parser.add_argument("--measure", default="", help="Çalışan sunucunun adresi, örn. http://127.0.0.1:8000")
        parser.add_argument("--requests", type=int, default=100)
        parser.add_argument("--clean", action="store_true")

    def handle(self, *args, **options):
        if settings.IS_PRODUCTION:
            raise CommandError("Bu komut canlı ortamda çalışmaz.")
        if options["clean"]:
            deleted, _ = User.objects.filter(email__startswith=MARK).delete()
            self.stdout.write(f"Sentetik kayıtlar silindi ({deleted} satır).")
        if options["seed"]:
            self._seed(options["seed"])
        if options["measure"]:
            self._measure(options["measure"].rstrip("/"), options["requests"])

    def _seed(self, total):
        districts = list(District.objects.select_related("province"))
        breeds = list(Breed.objects.select_related("species"))
        if not districts:
            raise CommandError("Önce `demo` komutuyla ilçeleri yükle.")
        rng = random.Random(42)
        owners = [
            User(email=f"{MARK}{i}@example.test", display_name=f"Sentetik {i}", verified_at=timezone.now(), is_demo=True)
            for i in range(200)
        ]
        for owner in owners:
            owner.set_unusable_password()
        User.objects.bulk_create(owners, ignore_conflicts=True)
        owners = list(User.objects.filter(email__startswith=MARK))
        now = timezone.now()
        rows = []
        for index in range(total):
            breed, district = rng.choice(breeds), rng.choice(districts)
            species = breed.species
            purposes = ["breeding", "meat", "egg"] if species.group == "poultry" else ["breeding", "meat", "milk"]
            qty = rng.randint(1, 60)
            low = rng.randint(30, 900)
            title = f"{district.name} {qty} {species.unit} {breed.title} {index}"
            published = now - timedelta(minutes=rng.randint(1, 29 * 24 * 60))
            rows.append(
                Listing(
                    owner=rng.choice(owners), kind=SALE, status=ACTIVE, completed_step=3, title=title, slug=slugify_tr(title),
                    description="Sentetik hız ölçümü kaydı. Gerçek ilan değildir.",
                    norm_text=normalize_tr(" ".join([title, species.title, district.province.name])),
                    district=district, species=species, breed=breed, purpose=rng.choice(purposes), sex=rng.choice(["female", "male", "mixed"]),
                    qty=qty, age_min_days=low, age_max_days=low + rng.randint(0, 300), split=qty > 1 and rng.random() < 0.5, price_mode="unit",
                    amount_kurus=rng.randint(200, 200000) * 100, published_at=published, first_published_at=published,
                    expires_at=published + timedelta(days=settings.LISTING_TTL_DAYS), rules_version=settings.RULES_VERSION, accepted_at=published, is_demo=True,
                )  # fmt: skip
            )
        Listing.objects.bulk_create(rows, batch_size=1000)
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE listings_listing")
        self.stdout.write(f"{total} sentetik ilan üretildi. Yayındaki toplam: {Listing.objects.filter(status=ACTIVE).count()}")

    def _measure(self, origin, count):
        if not origin.startswith(("http://", "https://")):
            raise CommandError("Adres http:// ya da https:// ile başlamalı.")
        def fetch(path):
            started = time.perf_counter()
            with urllib.request.urlopen(urllib.request.Request(origin + path, headers={"Accept": "text/html"}), timeout=30) as response:  # noqa: S310
                body = response.read()
                if response.status != 200:
                    raise CommandError(f"{path} {response.status} döndü")
            return (time.perf_counter() - started) * 1000, len(body)

        for path in PATHS * 3:  # ısınma
            fetch(path)
        times = []
        for index in range(count):
            times.append(fetch(PATHS[index % len(PATHS)])[0])
        times.sort()
        client = Client(HTTP_HOST="localhost")
        client.get(PATHS[0])
        queries = {}
        for path in PATHS:
            with CaptureQueriesContext(connection) as captured:
                client.get(path)
            queries[path] = len(captured)
        with connection.cursor() as cursor:
            cursor.execute("SHOW server_version")
            pg = cursor.fetchone()[0]
        result = {
            "active_listings": Listing.objects.filter(status=ACTIVE).count(),
            "requests": count,
            "p50_ms": round(statistics.median(times), 1),
            "p95_ms": round(times[max(0, int(round(0.95 * count)) - 1)], 1),
            "max_ms": round(times[-1], 1),
            "sql_queries_per_page": queries,
            "environment": {"python": platform.python_version(), "postgres": pg, "machine": platform.machine(), "cpus": __import__("os").cpu_count()},
        }
        self.stdout.write(json.dumps(result, ensure_ascii=False, indent=2))
