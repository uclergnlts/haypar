from django.core.management.base import BaseCommand

from apps.insights.selectors import pilot_metrics


class Command(BaseCommand):
    help = "Pilot ölçümlerini yazdırır. Hedefler varsayımdır, sonuç değildir."

    def handle(self, *args, **options):
        for key, value in pilot_metrics().items():
            self.stdout.write(f"{key}: {value}")
