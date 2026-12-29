"""Şifreli yedek: PostgreSQL dökümü + özel medya + bütünlük listesi.

Çıktı BACKUP_DIR/haypar-<zaman>.tar.enc dosyasıdır (AES-256, PBKDF2). Parola
BACKUP_PASSPHRASE ortam değişkeninden okunur, komut satırına ve loglara yazılmaz.
"""

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

TABLES = ["accounts_user", "listings_listing", "listings_media", "messaging_thread", "messaging_message", "moderation_audit"]


def pg_env():
    db = settings.DATABASES["default"]
    env = {**os.environ, "PGPASSWORD": db.get("PASSWORD") or ""}
    args = ["-h", db.get("HOST") or "localhost", "-p", str(db.get("PORT") or 5432), "-U", db["USER"]]
    return env, args


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def passphrase():
    value = os.environ.get("BACKUP_PASSPHRASE", "")
    if len(value) < 16:
        raise CommandError("BACKUP_PASSPHRASE en az 16 karakter olmalı. Yedek şifresiz alınmaz.")
    return value


class Command(BaseCommand):
    help = "Veritabanı ve özel medyanın şifreli yedeğini alır."

    def handle(self, *args, **options):
        passphrase()
        target_dir = Path(settings.BACKUP_DIR)
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = timezone.now().strftime("%Y%m%d-%H%M%S")
        target = target_dir / f"haypar-{stamp}.tar.enc"
        media_root = Path(settings.MEDIA_ROOT)
        with tempfile.TemporaryDirectory(prefix="haypar-yedek-") as tmp:
            tmp = Path(tmp)
            env, conn = pg_env()
            dump = tmp / "db.dump"
            result = subprocess.run(["pg_dump", *conn, "-Fc", "--no-owner", "-f", str(dump), settings.DATABASES["default"]["NAME"]], env=env, capture_output=True, timeout=3600)
            if result.returncode != 0:
                raise CommandError("pg_dump başarısız: " + result.stderr.decode(errors="replace")[-300:])
            counts = {}
            with connection.cursor() as cursor:
                for table in TABLES:
                    cursor.execute(f'SELECT count(*) FROM "{table}"')  # noqa: S608 - sabit tablo adları
                    counts[table] = cursor.fetchone()[0]
            files = {}
            for path in sorted(media_root.rglob("*")) if media_root.exists() else []:
                if path.is_file() and "quarantine" not in path.relative_to(media_root).parts and not path.name.startswith(".probe-"):
                    files[str(path.relative_to(media_root))] = {"bytes": path.stat().st_size, "sha256": sha256(path)}
            manifest = {"created_at": timezone.now().isoformat(), "counts": counts, "media": files, "db_sha256": sha256(dump)}
            (tmp / "manifest.json").write_text(json.dumps(manifest))
            plain = tmp / "backup.tar"
            with tarfile.open(plain, "w") as archive:
                archive.add(dump, "db.dump")
                archive.add(tmp / "manifest.json", "manifest.json")
                for name in files:
                    archive.add(media_root / name, "media/" + name)
            partial = target.with_suffix(".part")
            result = subprocess.run(
                ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt", "-pass", "env:BACKUP_PASSPHRASE", "-in", str(plain), "-out", str(partial)],
                capture_output=True, timeout=3600,
            )  # fmt: skip
            if result.returncode != 0:
                partial.unlink(missing_ok=True)
                raise CommandError("Şifreleme başarısız.")
            shutil.move(partial, target)
        os.chmod(target, 0o600)
        self.stdout.write(f"Yedek alındı: {target} ({target.stat().st_size} bayt, {len(files)} medya dosyası)")
