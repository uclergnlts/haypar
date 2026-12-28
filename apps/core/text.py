"""Metin temizliği, Türkçe arama normalizasyonu ve inceleme işaretleri."""

import re
import unicodedata

_TR_LOWER = str.maketrans({"İ": "i", "I": "ı"})
_FOLD = str.maketrans({"ı": "i", "ş": "s", "ğ": "g", "ü": "u", "ö": "o", "ç": "c", "â": "a", "î": "i", "û": "u"})
_TAG = re.compile(r"<\s*/?\s*[a-zA-Z!][^>]*>|&[a-zA-Z#0-9]+;")
_SPACE = re.compile(r"[ \t\f\v\u00a0]+")
_PHONE = re.compile(r"(?:\+?9?0?[\s.\-()]*)?5(?:[\s.\-()]*\d){9}|(?:\d[\s.\-()]*){10,}")
_EMAIL = re.compile(r"[\w.+-]+\s*(?:@|\(at\)|\[at\])\s*[\w-]+\s*(?:\.|\(dot\)|nokta)\s*[a-z]{2,}", re.IGNORECASE)
_LINK = re.compile(
    r"https?://|www\.|\b[\w-]+\.(?:com|net|org|co|tr|io|me|app|xyz)\b|wa\.me|whatsapp|telegram|instagram|t\.me",
    re.IGNORECASE,
)
_PAYMENT = re.compile(r"kapora|iban|havale|\beft\b|ön ödeme|on odeme|peşinat|pesinat|depozito|\btr\d{2}", re.IGNORECASE)


def lower_tr(text):
    return text.translate(_TR_LOWER).lower()


def normalize_tr(text):
    """Aksansız, küçük harfli arama metni. 'IŞIK İğde' -> 'isik igde'."""
    lowered = lower_tr(text or "").translate(_FOLD)
    decomposed = unicodedata.normalize("NFKD", lowered)
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


def slugify_tr(text):
    return normalize_tr(text).replace(" ", "-")[:80] or "ilan"


def clean_line(text):
    return _SPACE.sub(" ", (text or "").replace("\r", " ").replace("\n", " ")).strip()


def clean_block(text):
    lines = [_SPACE.sub(" ", line).strip() for line in (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def has_html(text):
    return bool(_TAG.search(text or ""))


def contact_flags(text):
    """Kamusal metinde iletişim ve ödeme izlerini arar."""
    flags = []
    if _PHONE.search(text or ""):
        flags.append("phone")
    if _EMAIL.search(text or ""):
        flags.append("email")
    if _LINK.search(text or ""):
        flags.append("link")
    if _PAYMENT.search(text or ""):
        flags.append("payment")
    return flags


FLAG_LABELS = {
    "phone": "Metinde telefon numarası var",
    "email": "Metinde e-posta adresi var",
    "link": "Metinde dış bağlantı ya da uygulama adı var",
    "payment": "Metinde ödeme veya kapora isteği var",
    "price_low": "Fiyat benzer ilanlara göre çok düşük",
    "price_high": "Fiyat benzer ilanlara göre çok yüksek",
}
CONTACT_FLAGS = ("phone", "email", "link", "payment")
PRICE_FLAGS = ("price_low", "price_high")


def locative(name):
    """Bulunma eki: Polatlı’da, Merkez’de, Çubuk’ta."""
    lowered = lower_tr(name or "")
    vowels = [ch for ch in lowered if ch in "aeıioöuü"]
    back = bool(vowels) and vowels[-1] in "aıou"
    hard = lowered[-1:] in "pçtkfhsş"
    return f"{name}’{'t' if hard else 'd'}{'a' if back else 'e'}"
