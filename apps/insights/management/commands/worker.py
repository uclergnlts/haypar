import signal
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from apps.insights import services


class Command(BaseCommand):
    help = "Arka plan işlerini PostgreSQL kuyruğundan alıp çalıştırır."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Bekleyen işleri bitir ve çık.")
        parser.add_argument("--interval", type=float, default=2.0)

    def handle(self, *args, **options):
        self.stop = False
        signal.signal(signal.SIGTERM, self._stop)
        signal.signal(signal.SIGINT, self._stop)
        while not self.stop:
            close_old_connections()
            try:
                services.beat()
                services.schedule_periodic()
                done = services.run_due(limit=50)
            except Exception as exc:  # noqa: BLE001 - veritabanı kesintisinde döngü sürer
                self.stderr.write(f"worker hatası: {type(exc).__name__}")
                done = 0
            if options["once"]:
                if not done:
                    break
                continue
            if not done:
                time.sleep(options["interval"])

    def _stop(self, *args):
        self.stop = True
