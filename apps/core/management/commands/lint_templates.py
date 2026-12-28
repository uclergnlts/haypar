"""Şablonları derler ve CSP ile çelişen satır içi stil/betik arar."""

import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.template.loader import get_template

BAD = [(re.compile(r"<script(?![^>]*\bsrc=)", re.I), "satır içi betik"), (re.compile(r"\sstyle=", re.I), "satır içi stil"), (re.compile(r"\son[a-z]+=", re.I), "satır içi olay"), (re.compile(r"<style", re.I), "style etiketi")]


class Command(BaseCommand):
    help = "Tüm şablonları derler, satır içi stil ve betik bulunmadığını doğrular."

    def handle(self, *args, **options):
        root = Path(settings.BASE_DIR) / "templates"
        problems = []
        files = sorted(root.rglob("*.html")) + sorted(root.rglob("*.txt"))
        for path in files:
            name = str(path.relative_to(root))
            try:
                get_template(name)
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{name}: derlenemedi ({exc})")
            text = path.read_text()
            for pattern, label in BAD:
                if path.suffix == ".html" and pattern.search(text):
                    problems.append(f"{name}: {label}")
        if problems:
            raise CommandError("\n".join(problems))
        self.stdout.write(f"{len(files)} şablon derlendi, satır içi stil ya da betik yok.")
