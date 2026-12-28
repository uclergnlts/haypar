"""`.env` yoksa .env.example'dan üretir ve sırları yerelde doldurur. Var olan dosyaya dokunmaz."""

import re
import secrets
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
target = root / ".env"
if target.exists():
    print(".env zaten var, değiştirilmedi.")
    sys.exit(0)
local = len(sys.argv) > 1 and sys.argv[1] == "local"
text = (root / ".env.example").read_text()
values = {"SECRET_KEY": secrets.token_urlsafe(48), "POSTGRES_PASSWORD": secrets.token_hex(16), "BACKUP_PASSPHRASE": secrets.token_urlsafe(24)}
lines = []
for line in text.splitlines():
    match = re.match(r"^([A-Z_]+)=", line)
    if match and match.group(1) in values:
        line = f"{match.group(1)}={values[match.group(1)]}"
    else:
        line = re.sub(r"\s+#.*$", "", line) if match else line
    lines.append(line)
target.write_text("\n".join(lines) + "\n")
target.chmod(0o600)
print(".env oluşturuldu. Sırlar bu makinede üretildi, ekrana yazılmadı.")
