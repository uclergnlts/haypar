from django import forms

from apps.catalog.models import MAMMAL, POULTRY, Breed, District, Province, Species
from apps.core.forms import BaseForm
from apps.core.money import MAX_TOTAL_KURUS, MoneyError, parse_tl
from apps.core.text import clean_block, clean_line, has_html

from .models import PURPOSES, RADII, SALE, SEXES, WANT

AGE_UNITS = [("day", "gün"), ("month", "ay"), ("year", "yıl")]
AGE_FACTOR = {"day": 1, "month": 30, "year": 365}
MAX_AGE_DAYS = 14600
ATTR_KEYS = ("live_weight_kg", "pregnancy", "milk_l_day", "eggs_week")
PREGNANCY = [("", "Belirtme"), ("unknown", "Bilinmiyor"), ("yes", "Gebe"), ("no", "Gebe değil")]
PREGNANCY_LABELS = {"unknown": "Bilinmiyor", "yes": "Gebe (satıcı beyanı)", "no": "Gebe değil (satıcı beyanı)"}


def split_age(min_days, max_days):
    """Gün değerlerini forma en uygun birimle geri yazar."""
    for unit in ("year", "month"):
        factor = AGE_FACTOR[unit]
        if min_days % factor == 0 and max_days % factor == 0 and (min_days or max_days):
            return min_days // factor, max_days // factor, unit
    return min_days, max_days, "day"


class AnimalForm(BaseForm):
    """1. adım: hayvan bilgileri."""

    species = forms.ModelChoiceField(label="Tür", queryset=Species.objects.filter(enabled=True), to_field_name="slug", empty_label="Tür seç")
    breed = forms.CharField(label="Irk", required=False)
    purpose = forms.ChoiceField(label="Amaç", choices=[("", "Amaç seç")] + PURPOSES)
    sex = forms.ChoiceField(label="Cinsiyet", choices=[("", "Cinsiyet seç")] + SEXES)
    qty = forms.IntegerField(label="Adet", min_value=1, max_value=100000)
    age_min = forms.IntegerField(label="En küçük yaş", min_value=0, max_value=MAX_AGE_DAYS)
    age_max = forms.IntegerField(label="En büyük yaş", min_value=0, max_value=MAX_AGE_DAYS, required=False, help_text="Hepsi aynı yaştaysa boş bırak.")
    age_unit = forms.ChoiceField(label="Yaş birimi", choices=AGE_UNITS, help_text="Ay 30, yıl 365 gün sayılır. Yaklaşık değerdir.")
    live_weight_kg = forms.IntegerField(label="Canlı ağırlık (kg)", min_value=1, max_value=2000, required=False)
    pregnancy = forms.ChoiceField(label="Gebelik", choices=PREGNANCY, required=False)
    milk_l_day = forms.DecimalField(label="Günlük süt (litre)", min_value=0, max_value=100, max_digits=4, decimal_places=1, required=False)
    eggs_week = forms.IntegerField(label="Haftalık yumurta", min_value=0, max_value=7, required=False)

    def __init__(self, data=None, *args, kind=SALE, **kwargs):
        self.kind = kind
        self.unknown_attrs = []
        if data is not None and isinstance(data.get("attrs"), dict):
            data = dict(data)
            for key, value in data.pop("attrs").items():
                if key in ATTR_KEYS:
                    data[key] = value
                else:
                    self.unknown_attrs.append(str(key)[:30])
        super().__init__(data, *args, **kwargs)
        if kind == WANT:
            self.fields["breed"].help_text = "Boş bırakırsan tüm ırklar kabul edilir."
        else:
            self.fields["sex"].choices = [c for c in self.fields["sex"].choices if c[0] != "any"]

    def clean(self):
        data = super().clean()
        species = data.get("species")
        if self.unknown_attrs:
            self.add_error(None, "Bilinmeyen özellik gönderildi: " + ", ".join(self.unknown_attrs))
        if species is None:
            return data
        slug = (data.get("breed") or "").strip()
        data["breed_obj"] = None
        if slug:
            breed = Breed.objects.filter(species=species, slug=slug, enabled=True).first()
            if breed is None:
                self.add_error("breed", "Bu ırk seçilen türe ait değil.")
            data["breed_obj"] = breed
        elif self.kind == SALE:
            self.add_error("breed", "Irk seç. Emin değilsen Diğer ya da Melez seç.")
        purpose = data.get("purpose")
        if purpose == "milk" and species.group != MAMMAL:
            self.add_error("purpose", "Süt amacı yalnız sığır, koyun ve keçide seçilebilir.")
        if purpose == "egg" and species.group != POULTRY:
            self.add_error("purpose", "Yumurta amacı yalnız kanatlılarda seçilebilir.")
        if data.get("sex") == "any" and self.kind != WANT:
            self.add_error("sex", "Satılık ilanda cinsiyeti belirtmelisin.")
        self._clean_age(data)
        self._clean_attrs(data, species)
        return data

    def _clean_age(self, data):
        low, unit = data.get("age_min"), data.get("age_unit")
        if low is None or unit not in AGE_FACTOR:
            return
        high = data.get("age_max")
        factor = AGE_FACTOR[unit]
        min_days = low * factor
        max_days = min_days if high is None else high * factor
        if min_days > MAX_AGE_DAYS:
            self.add_error("age_min", "Yaş en çok 40 yıl olabilir.")
        if max_days > MAX_AGE_DAYS:
            self.add_error("age_max", "Yaş en çok 40 yıl olabilir.")
        if max_days < min_days:
            self.add_error("age_max", "En büyük yaş, en küçük yaştan az olamaz.")
        data["age_min_days"], data["age_max_days"] = min_days, max_days

    def _clean_attrs(self, data, species):
        allowed = set()
        if self.kind == SALE:
            if species.group == MAMMAL:
                allowed.add("live_weight_kg")
                if data.get("sex") == "female":
                    allowed.update({"pregnancy", "milk_l_day"})
            else:
                allowed.add("eggs_week")
        attrs = {}
        for key in ATTR_KEYS:
            value = data.get(key)
            if value in (None, ""):
                continue
            if key not in allowed:
                self.add_error(key, "Bu özellik seçilen tür, cinsiyet ya da ilan tipi için geçerli değil.")
                continue
            attrs[key] = float(value) if key == "milk_l_day" else value
        data["attrs"] = attrs


class PriceForm(BaseForm):
    """2. adım: fiyat ve yer."""

    sale_mode = forms.ChoiceField(label="Satış biçimi", choices=[("single", "Tek tek satarım"), ("bulk", "Yalnız toplu satarım")], required=False)
    price_mode = forms.ChoiceField(label="Fiyatı nasıl gireceksin?", choices=[("unit", "Adet fiyatı"), ("total", "Toplam fiyat")], required=False)
    amount = forms.CharField(label="Tutar (TL)", max_length=24, widget=forms.TextInput(attrs={"inputmode": "decimal", "autocomplete": "off"}))
    province = forms.ModelChoiceField(label="İl", queryset=Province.objects.all(), to_field_name="code", empty_label="İl seç")
    district = forms.ModelChoiceField(label="İlçe", queryset=District.objects.select_related("province"), empty_label="İlçe seç")
    radius_km = forms.TypedChoiceField(
        label="Arama yarıçapı",
        choices=[("", "Yalnız kendi ilçem")] + [(str(r), f"{r} km") for r in RADII],
        coerce=int,
        empty_value=None,
        required=False,
    )

    def __init__(self, *args, listing, **kwargs):
        super().__init__(*args, **kwargs)
        self.listing = listing
        if listing.kind == WANT:
            self.fields["amount"].label = f"En yüksek bütçe (TL/{listing.unit_label})"
            del self.fields["sale_mode"], self.fields["price_mode"]
        else:
            del self.fields["radius_km"]
        self.fields["district"].error_messages["invalid_choice"] = "Listeden bir ilçe seç."

    def clean_amount(self):
        try:
            return parse_tl(self.cleaned_data["amount"])
        except MoneyError as exc:
            raise forms.ValidationError(str(exc)) from exc

    def clean(self):
        data = super().clean()
        listing = self.listing
        province, district = data.get("province"), data.get("district")
        if province and district and district.province_id != province.pk:
            self.add_error("district", "Bu ilçe seçilen ile ait değil.")
        if listing.kind == WANT:
            data["split"], data["price_mode"] = False, "unit"
            if data.get("radius_km") and district and not district.has_coords:
                self.add_error("radius_km", "Bu ilçe için mesafe verisi yok. “Yalnız kendi ilçem” seç.")
        elif listing.qty == 1:
            data["split"], data["price_mode"] = False, "unit"
        else:
            mode = data.get("sale_mode")
            if not mode:
                self.add_error("sale_mode", "Satış biçimini seç.")
            if not data.get("price_mode"):
                self.add_error("price_mode", "Fiyat türünü seç.")
            data["split"] = mode == "single"
            if data["split"] and data.get("price_mode") == "total":
                self.add_error("price_mode", "Tek tek satışta adet fiyatı girmelisin.")
        amount = data.get("amount")
        if amount and data.get("price_mode") == "unit" and amount * listing.qty > MAX_TOTAL_KURUS:
            self.add_error("amount", "Toplam tutar en çok 100 milyar TL olabilir.")
        return data


class StoryForm(BaseForm):
    """3. adım: anlatım."""

    title = forms.CharField(label="Başlık", min_length=10, max_length=100)
    description = forms.CharField(label="Açıklama", min_length=30, max_length=3000, widget=forms.Textarea(attrs={"rows": 7}))

    def clean_title(self):
        value = clean_line(self.cleaned_data["title"])
        if has_html(value):
            raise forms.ValidationError("Başlıkta HTML kullanılamaz.")
        if len(value) < 10:
            raise forms.ValidationError("En az 10 karakter yazmalısın.")
        return value

    def clean_description(self):
        value = clean_block(self.cleaned_data["description"])
        if has_html(value):
            raise forms.ValidationError("Açıklamada HTML kullanılamaz.")
        if len(value) < 30:
            raise forms.ValidationError("En az 30 karakter yazmalısın.")
        return value
