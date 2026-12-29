"""Yedeği yalıtılmış geçici veritabanına ve dizine geri yükleyip doğrular.

Canlı veritabanına ve medya dizinine dokunmaz. Denetimler: kayıt sayıları,
medya dosyası bütünlüğü (SHA-256) ve geri yüklenen bir hesabın parola özetinin
giriş için kullanılabilir olması. Bitince geçici veritabanı silinir.
"""

import json
import subprocess
import tarfile
import tempfile
import uuid
from pathlib import Path

import psycopg
from django.conf import settings
from django.contrib.auth.hashers import identify_hasher
from django.core.management.base import BaseCommand, CommandError

from .backup import TABLES, passphrase, pg_env, sha256


class Command(BaseCommand):
    help = "Son (ya da verilen) yedeği geçici ortama geri yükleyip doğrular."

    def add_arguments(self, parser):
        parser.add_argument("file", nargs="?", help="Yedek dosyası. Verilmezse BACKUP_DIR içindeki en yeni yedek.")

    def handle(self, *args, **options):
        passphrase()
        source = Path(options["file"]) if options["file"] else None
        if source is None:
            found = sorted(Path(settings.BACKUP_DIR).glob("haypar-*.tar.enc"))
            if not found:
                raise CommandError("Yedek bulunamadı. Önce `backup` komutunu çalıştır.")
            source = found[-1]
        db = settings.DATABASES["default"]
        env, conn = pg_env()
        temp_db = "haypar_restore_" + uuid.uuid4().hex[:10]
        admin = {"host": db.get("HOST") or "localhost", "port": db.get("PORT") or 5432, "user": db["USER"], "password": db.get("PASSWORD") or ""}
        problems = []
        with tempfile.TemporaryDirectory(prefix="haypar-geri-") as tmp:
            tmp = Path(tmp)
            plain = tmp / "backup.tar"
            result = subprocess.run(
                ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-pass", "env:BACKUP_PASSPHRASE", "-in", str(source), "-out", str(plain)],
                capture_output=True, timeout=3600,
            )  # fmt: skip
            if result.returncode != 0:
                raise CommandError("Yedek açılamadı. Parola yanlış ya da dosya bozuk.")
            with tarfile.open(plain) as archive:
                archive.extractall(tmp / "out", filter="data")
            manifest = json.loads((tmp / "out" / "manifest.json").read_text())
            if sha256(tmp / "out" / "db.dump") != manifest["db_sha256"]:
                problems.append("Veritabanı dökümünün özeti tutmuyor.")
            with psycopg.connect(dbname="postgres", autocommit=True, **admin) as server:
                server.execute(f'CREATE DATABASE "{temp_db}"')
            try:
                result = subprocess.run(["pg_restore", *conn, "--no-owner", "-d", temp_db, str(tmp / "out" / "db.dump")], env=env, capture_output=True, timeout=3600)
                if result.returncode != 0:
                    problems.append("pg_restore hata verdi: " + result.stderr.decode(errors="replace")[-300:])
                with psycopg.connect(dbname=temp_db, **admin) as restored:
                    for table in TABLES:
                        count = restored.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]  # noqa: S608 - sabit tablo adları
                        if count != manifest["counts"][table]:
                            problems.append(f"{table}: beklenen {manifest['counts'][table]}, bulunan {count}")
                    row = restored.execute("SELECT password FROM accounts_user WHERE status = 'active' AND password LIKE '%$%' ORDER BY created_at LIMIT 1").fetchone()
                    if manifest["counts"]["accounts_user"] and row is None:
                        problems.append("Giriş yapabilecek hesap bulunamadı.")
                    elif row is not None:
                        try:
                            identify_hasher(row[0])
                        except ValueError:
                            problems.append("Geri yüklenen parola özeti tanınmıyor, giriş çalışmaz.")
                    trigger = restored.execute("SELECT count(*) FROM pg_trigger WHERE tgrelid = 'moderation_audit'::regclass AND NOT tgisinternal").fetchone()[0]
                    if not trigger:
                        problems.append("Audit koruma tetikleyicisi geri yüklenmedi.")
            finally:
                with psycopg.connect(dbname="postgres", autocommit=True, **admin) as server:
                    server.execute(f'DROP DATABASE IF EXISTS "{temp_db}" WITH (FORCE)')
            for name, meta in manifest["media"].items():
                path = tmp / "out" / "media" / name
                if not path.is_file() or path.stat().st_size != meta["bytes"] or sha256(path) != meta["sha256"]:
                    problems.append(f"Medya dosyası eksik ya da bozuk: {name}")
        if problems:
            raise CommandError("Geri yükleme denemesi BAŞARISIZ:\n- " + "\n- ".join(problems[:20]))
        total = sum(manifest["counts"].values())
        self.stdout.write(f"Geri yükleme denemesi başarılı: {source.name}, {total} kayıt ve {len(manifest['media'])} medya dosyası doğrulandı, giriş özeti geçerli.")
