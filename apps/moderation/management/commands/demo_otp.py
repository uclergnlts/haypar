from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django_otp.oath import TOTP
from django_otp.plugins.otp_totp.models import TOTPDevice


class Command(BaseCommand):
    help = "Yerel demo moderatörü için güncel ikinci adım kodunu yazdırır."

    def add_arguments(self, parser):
        parser.add_argument("user", help="denetci ya da yonetici")

    def handle(self, *args, **options):
        if settings.APP_ENV not in ("local", "test"):
            raise CommandError("Bu komut yalnız yerel ortamda çalışır.")
        device = TOTPDevice.objects.filter(user__email=f"{options['user']}@example.test", user__is_demo=True, confirmed=True).first()
        if device is None:
            raise CommandError("Demo yetkilisi bulunamadı. Önce `make demo` çalıştır.")
        totp = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
        self.stdout.write(f"{totp.token():0{device.digits}d}")
