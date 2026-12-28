import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.catalog.models import District, Province
from apps.catalog.selectors import clear_cache


class Command(BaseCommand):
    help = "Sürümlü ilçe kaynağını içe aktarır. CSV sütunları: province_code,name,lat,lon"

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--source-version", required=True, help="Kaynak adı ve sürümü, örn. kurum-2026-01")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        provinces = {p.code: p for p in Province.objects.all()}
        seen, rows, invalid, duplicate, unknown = set(), [], [], [], []
        try:
            handle = open(options["path"], encoding="utf-8-sig", newline="")  # noqa: SIM115
        except OSError as exc:
            raise CommandError(f"Dosya açılamadı: {exc}") from exc
        with handle:
            for number, row in enumerate(csv.DictReader(handle), start=2):
                code = (row.get("province_code") or "").strip().zfill(2)
                name = (row.get("name") or "").strip()
                if code not in provinces or not name:
                    unknown.append(number)
                    continue
                if (code, name) in seen:
                    duplicate.append(f"{code} {name}")
                    continue
                seen.add((code, name))
                try:
                    lat, lon = float(row["lat"]), float(row["lon"])
                    if not (35 <= lat <= 43 and 25 <= lon <= 45):
                        raise ValueError
                except (KeyError, TypeError, ValueError):
                    invalid.append(f"{code} {name}")
                    lat = lon = None
                rows.append((provinces[code], name, lat, lon))
        if not options["dry_run"]:
            with transaction.atomic():
                for province, name, lat, lon in rows:
                    District.objects.update_or_create(province=province, name=name, defaults={"lat": lat, "lon": lon, "source_version": options["source_version"]})
            clear_cache()
        covered = {province.code for province, *_ in rows}
        missing = sorted(set(provinces) - covered)
        self.stdout.write(f"Okunan ilçe: {len(rows)}{' (kuru çalıştırma, yazılmadı)' if options['dry_run'] else ''}")
        self.stdout.write(f"İlçesi olmayan il sayısı: {len(missing)}{' (' + ', '.join(missing) + ')' if missing else ''}")
        self.stdout.write(f"Geçersiz koordinat (mesafe kapalı yüklendi): {len(invalid)}{' (' + '; '.join(invalid[:20]) + ')' if invalid else ''}")
        self.stdout.write(f"Mükerrer kayıt (atlandı): {len(duplicate)}{' (' + '; '.join(duplicate[:20]) + ')' if duplicate else ''}")
        self.stdout.write(f"Bilinmeyen il kodu ya da boş ad (satır no): {unknown[:20] if unknown else 0}")
