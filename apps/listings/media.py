"""Özel medya deposu: karantina, yeniden kodlama ve erişim yolları."""

import json
import logging
import os
import resource
import secrets
import shutil
import subprocess
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageOps

log = logging.getLogger("haypar.media")
IMAGE_WIDTHS = (480, 960, 1600)
IMAGE_EXT = {"jpeg": {".jpg", ".jpeg"}, "png": {".png"}, "webp": {".webp"}}
VIDEO_EXT = {"mp4": {".mp4"}, "webm": {".webm"}}
VARIANTS = {"image": {"480": "480.jpg", "960": "960.jpg", "1600": "1600.jpg"}, "video": {"video": "video.mp4", "poster": "poster.jpg"}}
Image.MAX_IMAGE_PIXELS = settings.MAX_IMAGE_PIXELS * 2


class MediaRejected(Exception):
    """Dosya kalıcı olarak kabul edilemez. Yeniden denemek sonucu değiştirmez."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def new_key():
    return secrets.token_hex(16)


def store_dir(key):
    return Path(settings.MEDIA_ROOT) / "store" / key[:2] / key


def quarantine_path(key):
    return Path(settings.MEDIA_ROOT) / "quarantine" / key


def variant_path(media, variant):
    name = VARIANTS.get(media.kind, {}).get(variant)
    return store_dir(media.private_key) / name if name else None


def sniff(head):
    """İlk baytlardan gerçek türü bulur. (kind, format) ya da None."""
    if head[:3] == b"\xff\xd8\xff":
        return "image", "jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image", "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image", "webp"
    if head[4:8] == b"ftyp":
        return "video", "mp4"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "video", "webm"
    return None


def check_upload(upload):
    """Uzantı, içerik ve boyutu eşleştirir. (kind, hata iletisi) döndürür."""
    name = os.path.basename(upload.name or "")
    ext = os.path.splitext(name)[1].lower()
    upload.seek(0)
    found = sniff(upload.read(16))
    upload.seek(0)
    if found is None:
        return None, "Yalnız JPEG, PNG, WebP fotoğraf ya da MP4, WebM video yükleyebilirsin."
    kind, fmt = found
    allowed = (IMAGE_EXT if kind == "image" else VIDEO_EXT)[fmt]
    if ext not in allowed:
        return None, "Dosya uzantısı içeriğiyle uyuşmuyor."
    limit = settings.MAX_IMAGE_BYTES if kind == "image" else settings.MAX_VIDEO_BYTES
    if upload.size > limit:
        return None, "Fotoğraf en çok 8 MB olabilir." if kind == "image" else "Video en çok 50 MB olabilir."
    if upload.size == 0:
        return None, "Dosya boş."
    if kind == "image":
        try:
            with Image.open(upload, formats=["JPEG", "PNG", "WEBP"]) as img:
                width, height = img.size
        except Exception:  # noqa: BLE001 - Pillow çok çeşitli hata fırlatır
            return None, "Fotoğraf okunamadı. Dosya bozuk olabilir."
        finally:
            upload.seek(0)
        if width * height > settings.MAX_IMAGE_PIXELS:
            return None, "Fotoğraf en çok 24 megapiksel olabilir."
    return kind, None


def save_to_quarantine(upload):
    key = new_key()
    path = quarantine_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as out:
        for chunk in upload.chunks():
            out.write(chunk)
    return key


def _limits():
    resource.setrlimit(resource.RLIMIT_CPU, (180, 180))
    resource.setrlimit(resource.RLIMIT_FSIZE, (300 * 1024 * 1024, 300 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _run(args, timeout=150):
    """Komut satırına kullanıcı metni katılmaz. Yalnız kendi ürettiğimiz yollar geçer."""
    return subprocess.run(  # noqa: S603
        args,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        check=False,
        preexec_fn=_limits,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C"},
        cwd="/tmp",
    )


def process_image(source, out_dir):
    try:
        with Image.open(source, formats=["JPEG", "PNG", "WEBP"]) as img:
            if (img.format or "").lower() not in IMAGE_EXT:
                raise MediaRejected("bad_format")
            if img.width * img.height > settings.MAX_IMAGE_PIXELS:
                raise MediaRejected("too_many_pixels")
            img.load()
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                canvas = Image.new("RGB", rgba.size, (250, 249, 245))
                canvas.paste(rgba, mask=rgba.split()[-1])
                img = canvas
            else:
                img = img.convert("RGB")
            out_dir.mkdir(parents=True, exist_ok=True)
            total = 0
            for width in IMAGE_WIDTHS:
                copy = img
                if img.width > width:
                    copy = img.resize((width, max(1, round(img.height * width / img.width))), Image.LANCZOS)
                target = out_dir / f"{width}.jpg"
                copy.save(target, "JPEG", quality=82, optimize=True)  # EXIF aktarılmaz
                total += target.stat().st_size
            return total
    except MediaRejected:
        raise
    except OSError as exc:
        if isinstance(exc, PermissionError) or getattr(exc, "errno", None) in (28, 30):
            raise
        raise MediaRejected("corrupt_image") from exc
    except Exception as exc:  # noqa: BLE001
        raise MediaRejected("corrupt_image") from exc


_DEMUXER = {"mp4": "mov", "webm": "matroska"}


def _input_args(source):
    """Çözücüyü dosyanın gerçek türüne sabitler ve yalnız yerel dosya okumaya izin verir.

    Böylece video kılığındaki bir oynatma listesi başka dosyaları ya da ağ adreslerini okutamaz.
    """
    with open(source, "rb") as handle:
        found = sniff(handle.read(16))
    if found is None or found[0] != "video":
        raise MediaRejected("corrupt_video")
    return ["-protocol_whitelist", "file", "-f", _DEMUXER[found[1]], "-i", str(source)]


def probe_video(source):
    result = _run([settings.FFPROBE_BIN, "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json", *_input_args(source)], 30)
    if result.returncode != 0:
        raise MediaRejected("corrupt_video")
    try:
        info = json.loads(result.stdout or b"{}")
        duration = float(info["format"]["duration"])
    except (ValueError, KeyError, TypeError) as exc:
        raise MediaRejected("corrupt_video") from exc
    if not any(s.get("codec_type") == "video" for s in info.get("streams", [])):
        raise MediaRejected("no_video_stream")
    return duration


def process_video(source, out_dir):
    duration = probe_video(source)
    if duration > settings.MAX_VIDEO_SECONDS + 0.05:
        raise MediaRejected("too_long")
    out_dir.mkdir(parents=True, exist_ok=True)
    video, poster = out_dir / "video.mp4", out_dir / "poster.jpg"
    encode = _run([
        settings.FFMPEG_BIN, "-nostdin", "-y", "-v", "error", *_input_args(source), "-an", "-sn", "-map_metadata", "-1",
        "-vf", "scale=-2:'min(720,ih)'", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", "-t", str(settings.MAX_VIDEO_SECONDS), str(video),
    ])  # fmt: skip
    if encode.returncode != 0 or not video.exists():
        raise MediaRejected("encode_failed")
    still = _run([settings.FFMPEG_BIN, "-nostdin", "-y", "-v", "error", "-protocol_whitelist", "file", "-f", "mov", "-i", str(video), "-frames:v", "1", "-vf", "scale=960:-2", str(poster)], 60)
    if still.returncode != 0 or not poster.exists():
        raise MediaRejected("poster_failed")
    return video.stat().st_size + poster.stat().st_size, int(duration * 1000)


def process(media):
    """Kuyruktaki medyayı işler. Kalıcı ret durumunda state=failed yazar."""
    if media.state != "queued":
        return media
    source = quarantine_path(media.source_key) if media.source_key else None
    out_dir = store_dir(media.private_key)
    try:
        if source is None or not source.exists():
            raise MediaRejected("source_missing")
        if media.kind == "image":
            media.bytes = process_image(source, out_dir)
        else:
            media.bytes, media.duration_ms = process_video(source, out_dir)
            media.preview_key = media.private_key
        media.state, media.error_code = "ready", ""
    except MediaRejected as exc:
        shutil.rmtree(out_dir, ignore_errors=True)
        media.state, media.error_code = "failed", exc.code
    except subprocess.TimeoutExpired:
        shutil.rmtree(out_dir, ignore_errors=True)
        media.state, media.error_code = "failed", "timeout"
    if source is not None:
        source.unlink(missing_ok=True)  # kaynak dosya işlem sonrası temizlenir
    media.source_key = ""
    media.save()
    return media


def delete_files(media):
    shutil.rmtree(store_dir(media.private_key), ignore_errors=True)
    if media.source_key:
        quarantine_path(media.source_key).unlink(missing_ok=True)


def delete_listing_files(listing):
    for media in listing.media.all():
        delete_files(media)


ERROR_TEXT = {
    "corrupt_image": "Fotoğraf bozuk, okunamadı.",
    "bad_format": "Dosya türü desteklenmiyor.",
    "too_many_pixels": "Fotoğraf 24 megapikselden büyük.",
    "corrupt_video": "Video okunamadı.",
    "no_video_stream": "Dosyada görüntü yok.",
    "too_long": "Video 30 saniyeden uzun.",
    "encode_failed": "Video dönüştürülemedi.",
    "poster_failed": "Video kapağı üretilemedi.",
    "source_missing": "Yüklenen dosya bulunamadı. Tekrar yükle.",
    "timeout": "Dosya zamanında işlenemedi.",
}
