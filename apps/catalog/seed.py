"""Başlangıç sözlüğü. Migration ve testler aynı listeyi kullanır."""

PROVINCES = [
    ("01", "Adana"), ("02", "Adıyaman"), ("03", "Afyonkarahisar"), ("04", "Ağrı"), ("05", "Amasya"), ("06", "Ankara"),
    ("07", "Antalya"), ("08", "Artvin"), ("09", "Aydın"), ("10", "Balıkesir"), ("11", "Bilecik"), ("12", "Bingöl"),
    ("13", "Bitlis"), ("14", "Bolu"), ("15", "Burdur"), ("16", "Bursa"), ("17", "Çanakkale"), ("18", "Çankırı"),
    ("19", "Çorum"), ("20", "Denizli"), ("21", "Diyarbakır"), ("22", "Edirne"), ("23", "Elazığ"), ("24", "Erzincan"),
    ("25", "Erzurum"), ("26", "Eskişehir"), ("27", "Gaziantep"), ("28", "Giresun"), ("29", "Gümüşhane"), ("30", "Hakkâri"),
    ("31", "Hatay"), ("32", "Isparta"), ("33", "Mersin"), ("34", "İstanbul"), ("35", "İzmir"), ("36", "Kars"),
    ("37", "Kastamonu"), ("38", "Kayseri"), ("39", "Kırklareli"), ("40", "Kırşehir"), ("41", "Kocaeli"), ("42", "Konya"),
    ("43", "Kütahya"), ("44", "Malatya"), ("45", "Manisa"), ("46", "Kahramanmaraş"), ("47", "Mardin"), ("48", "Muğla"),
    ("49", "Muş"), ("50", "Nevşehir"), ("51", "Niğde"), ("52", "Ordu"), ("53", "Rize"), ("54", "Sakarya"),
    ("55", "Samsun"), ("56", "Siirt"), ("57", "Sinop"), ("58", "Sivas"), ("59", "Tekirdağ"), ("60", "Tokat"),
    ("61", "Trabzon"), ("62", "Tunceli"), ("63", "Şanlıurfa"), ("64", "Uşak"), ("65", "Van"), ("66", "Yozgat"),
    ("67", "Zonguldak"), ("68", "Aksaray"), ("69", "Bayburt"), ("70", "Karaman"), ("71", "Kırıkkale"), ("72", "Batman"),
    ("73", "Şırnak"), ("74", "Bartın"), ("75", "Ardahan"), ("76", "Iğdır"), ("77", "Yalova"), ("78", "Karabük"),
    ("79", "Kilis"), ("80", "Osmaniye"), ("81", "Düzce"),
]  # fmt: skip
PILOT = {"06", "42", "71", "40", "66"}

SPECIES = [
    ("cattle", "Sığır", "mammal", [("simental", "Simental"), ("holstayn", "Holştayn"), ("montofon", "Montofon"), ("yerli-kara", "Yerli Kara")]),
    ("sheep", "Koyun", "mammal", [("merinos", "Merinos"), ("akkaraman", "Akkaraman"), ("kivircik", "Kıvırcık")]),
    ("goat", "Keçi", "mammal", [("kil", "Kıl"), ("saanen", "Saanen"), ("ankara", "Ankara")]),
    ("chicken", "Tavuk", "poultry", [("ataks", "Ataks"), ("lohman", "Lohman"), ("sussex", "Sussex")]),
    ("turkey", "Hindi", "poultry", []),
    ("goose", "Kaz", "poultry", []),
    ("duck", "Ördek", "poultry", []),
    ("quail", "Bıldırcın", "poultry", []),
]
COMMON_BREEDS = [("diger", "Diğer"), ("melez", "Melez")]


def apply(Province, Species, Breed):
    """Aynı anahtarlarla günceller ya da oluşturur. Tekrar çalıştırmak veri çoğaltmaz."""
    for code, name in PROVINCES:
        Province.objects.update_or_create(code=code, defaults={"name": name, "pilot": code in PILOT})
    for position, (slug, title, group, breeds) in enumerate(SPECIES):
        species, _ = Species.objects.update_or_create(slug=slug, defaults={"title": title, "group": group, "position": position})
        for index, (breed_slug, breed_title) in enumerate(breeds + COMMON_BREEDS):
            Breed.objects.update_or_create(species=species, slug=breed_slug, defaults={"title": breed_title, "position": index})


# Kaynak: github.com/volkansenturk/turkiye-iller-ilceler, commit a518acb (2019). Liste DASK adres kodu sisteminden derlenmiş.
DISTRICT_SOURCE = "turkiye-iller-ilceler@a518acb"


def district_rows():
    """Paketle gelen ilçe listesi: (il kodu, ad). Koordinat içermez."""
    import csv
    from pathlib import Path

    path = Path(__file__).resolve().parent / "data" / "ilceler.csv"
    with open(path, encoding="utf-8", newline="") as handle:
        return [(row["province_code"], row["name"]) for row in csv.DictReader(handle)]


def apply_districts(Province, District):
    """Eksik ilçeleri ekler. Var olan kaydın koordinatına ve kaynağına dokunmaz."""
    provinces = {p.code: p for p in Province.objects.all()}
    existing = set(District.objects.values_list("province__code", "name"))
    new = [
        District(province=provinces[code], name=name, source_version=DISTRICT_SOURCE)
        for code, name in district_rows()
        if code in provinces and (code, name) not in existing
    ]
    District.objects.bulk_create(new)
    return len(new)
