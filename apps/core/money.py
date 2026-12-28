"""Para yalnız kuruş tam sayısıyla tutulur. Birim fiyat kesir olarak hesaplanır."""

import re
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction

MAX_TOTAL_KURUS = 100_000_000_000 * 100  # 100 milyar TL
_GROUPED = re.compile(r"^[1-9]\d{0,2}(\.\d{3})+(,\d{1,2})?$")
_PLAIN = re.compile(r"^(0|[1-9]\d*)(,\d{1,2})?$")


class MoneyError(ValueError):
    pass


def parse_tl(text):
    """'288.000,00' ya da '288000' girdisini kuruşa çevirir. Belirsiz girdiyi reddeder."""
    raw = (text if isinstance(text, str) else str(text if text is not None else "")).strip()
    raw = re.sub(r"\s*(tl|₺)$", "", raw, flags=re.IGNORECASE).strip()
    if not raw:
        raise MoneyError("Tutar yaz.")
    if not (_GROUPED.match(raw) or _PLAIN.match(raw)):
        raise MoneyError("Tutarı 288.000 ya da 288000,50 biçiminde yaz.")
    whole, _, frac = raw.partition(",")
    kurus = int(whole.replace(".", "")) * 100 + int((frac + "00")[:2])
    if kurus <= 0:
        raise MoneyError("Tutar sıfırdan büyük olmalı.")
    if kurus > MAX_TOTAL_KURUS:
        raise MoneyError("Tutar en çok 100 milyar TL olabilir.")
    return kurus


def _group(number):
    return f"{number:,}".replace(",", ".")


def format_kurus(kurus):
    """28800000 -> '288.000 TL', 3333 -> '33,33 TL'."""
    kurus = int(kurus)
    lira, rest = divmod(kurus, 100)
    return f"{_group(lira)},{rest:02d} TL" if rest else f"{_group(lira)} TL"


def input_value(kurus):
    """Form alanına geri yazılacak biçim."""
    if kurus is None:
        return ""
    return format_kurus(kurus)[:-3]


def round_half_up(fraction):
    """Kesirli kuruşu yarım yukarı yuvarlar. (kuruş, yuvarlandı mı) döndürür."""
    value = Decimal(fraction.numerator) / Decimal(fraction.denominator)
    rounded = int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    return rounded, Fraction(rounded) != fraction


def format_fraction(fraction):
    kurus, approx = round_half_up(fraction)
    return ("≈" if approx else "") + format_kurus(kurus)


def median(fractions):
    """Çift sayıda örnekte ortadaki ikisinin ortalaması."""
    values = sorted(fractions)
    if not values:
        return None
    mid = len(values) // 2
    if len(values) % 2:
        return values[mid]
    return (values[mid - 1] + values[mid]) / 2


_ONES = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
_SCALES = ["", "bin", "milyon", "milyar", "trilyon"]


def _three(number):
    hundreds, rest = divmod(number, 100)
    tens, ones = divmod(rest, 10)
    words = []
    if hundreds:
        words.append("yüz" if hundreds == 1 else _ONES[hundreds] + " yüz")
    if tens:
        words.append(_TENS[tens])
    if ones:
        words.append(_ONES[ones])
    return " ".join(words)


def number_words(number):
    if number == 0:
        return "sıfır"
    parts = []
    scale = 0
    while number:
        number, chunk = divmod(number, 1000)
        if chunk:
            if scale == 1 and chunk == 1:
                parts.append("bin")
            else:
                parts.append((_three(chunk) + " " + _SCALES[scale]).strip())
        scale += 1
    return " ".join(reversed(parts))


def words_tl(kurus):
    """28800000 -> 'iki yüz seksen sekiz bin Türk lirası'."""
    lira, rest = divmod(int(kurus), 100)
    text = number_words(lira) + " Türk lirası"
    if rest:
        text += " " + number_words(rest) + " kuruş"
    return text
