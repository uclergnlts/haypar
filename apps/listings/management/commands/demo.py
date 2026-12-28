from django.core.management.base import BaseCommand, CommandError

from apps.listings import demo


class Command(BaseCommand):
    help = "Deneme verisini yükler. Yalnız local ve test ortamında çalışır."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Önce demo kullanıcılarına ait kayıtları siler.")
        parser.add_argument("--passwords", action="store_true", help="Demo parolalarını ve doğrulama anahtarlarını yeniden üretip gösterir.")

    def handle(self, *args, **options):
        if not demo.allowed():
            raise CommandError("Demo verisi yalnız APP_ENV=local ya da test ve DEMO_ENABLED=1 iken yüklenir. Üretim veritabanında çalışmaz.")
        if options["reset"]:
            demo.reset_demo_users()
        seeder = demo.Seeder().run(reset_passwords=options["passwords"])
        self.stdout.write(self.style.SUCCESS("Demo verisi hazır."))
        if seeder.passwords:
            self.stdout.write("\nDemo hesapları (bu parolalar yalnız şimdi gösterilir):")
            for name, password in seeder.passwords.items():
                self.stdout.write(f"  {name}@example.test   parola: {password}")
        if seeder.secrets:
            self.stdout.write("\nYönetim ikinci adım (TOTP) anahtarları:")
            for name, secret in seeder.secrets.items():
                self.stdout.write(f"  {name}@example.test   anahtar: {secret}")
            self.stdout.write("  Güncel kodu görmek için: make otp user=denetci")
        if not seeder.passwords:
            self.stdout.write("Parolalar değişmedi. Yeniden üretmek için: make demo-passwords")
