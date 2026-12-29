# Veri kaynakları ve atıflar

Uygulama kodu dışındaki veriler ve nereden geldikleri.

| Veri | Kaynak | Lisans | Not |
|---|---|---|---|
| İlçe adları (973) | [volkansenturk/turkiye-iller-ilceler](https://github.com/volkansenturk/turkiye-iller-ilceler), commit `a518acb` | Depoda lisans dosyası yok | Depo, kaynağını DASK adres kodu sistemi olarak gösterir. Proje sahibinin seçimiyle kullanıldı |
| İlçe merkez koordinatları | [AEKHer/il-ilce-koordinat](https://github.com/AEKHer/il-ilce-koordinat), commit `cc0df81` | MIT | Koordinatlar OpenStreetMap Nominatim'den derlenmiş. © OpenStreetMap katkıcıları, [ODbL](https://www.openstreetmap.org/copyright) |
| Güncellik karşılaştırması | [ubeydeozdmr/turkiye-api](https://github.com/ubeydeozdmr/turkiye-api), 2025 veri seti | MIT | Yalnız denetim için kullanıldı, uygulamaya veri alınmadı |
| Sınır doğrulaması | [Pinlyx/turkiye-il-ilce](https://github.com/Pinlyx/turkiye-il-ilce) ilçe sınırları | ODbL | Yalnız denetim için kullanıldı, uygulamaya veri alınmadı |

## Yapılan denetim ve düzeltmeler

- İlçe adları BÜYÜK HARFTEN Türkçe kurallarıyla düzeltildi. Güncel listeyle karşılaştırıldı: 973 ilçenin tamamı eşleşti, yalnız “Bahşili” resmî yazımı olan “Bahşılı” olarak düzeltildi.
- Her koordinatın kendi ilçe sınırının içinde olup olmadığı denetlendi. 963 nokta içinde, 3 nokta sınıra 1,5 km'den yakın (olduğu gibi bırakıldı).
- 7 nokta yanlış ilçeye düşüyordu (Alanya, Seyhan, Bayat, Çorum Ortaköy, Palandöken, Arpaçay, Ergene). Bunlar ilçe merkezine göre elle düzeltildi ve yeniden sınır denetiminden geçti. Dosyada `coord_source` sütununda `elle` olarak işaretlidir.

Sitede mesafe filtresinin yanında “Konum verisi © OpenStreetMap katkıcıları” atfı gösterilir.

## Görseller, yazı tipi ve ikonlar

- Yazı tipi: Instrument Sans, SIL Open Font License 1.1 (`static/fonts/OFL.txt`).
- İkonlar: [Lucide](https://lucide.dev), ISC lisansı.
- `apps/listings/demo_photos/` yalnız deneme verisinde kullanılır, canlı sitede görünmez. Kaynakların bildirdiği lisanslar: `sigir-*` Myself Cows veri kümesi (CC BY 4.0, kırpıldı), `keci-*` Goat Image Dataset, Mendeley Data 4skwhnrscr (CC BY 4.0, kırpıldı), `koyun-*` Sheep Detection veri kümesi (CC0 1.0), `tavuk-1` Unsplash arşivi (CC0).

## Görseller, yazı tipi ve ikonlar

- Yazı tipi: Instrument Sans, SIL Open Font License 1.1 (`static/fonts/OFL.txt`).
- İkonlar: [Lucide](https://lucide.dev), ISC lisansı.
- `apps/listings/demo_photos/` yalnız deneme verisinde kullanılır, canlı sitede görünmez. Kaynakların bildirdiği lisanslar: `sigir-*` Myself Cows veri kümesi (CC BY 4.0, kırpıldı), `keci-*` Goat Image Dataset, Mendeley Data 4skwhnrscr (CC BY 4.0, kırpıldı), `koyun-*` Sheep Detection veri kümesi (CC0 1.0), `tavuk-1` Unsplash arşivi (CC0).

## Yazılım bağımlılıkları

Django, psycopg, Pillow, Gunicorn, WhiteNoise, django-otp. Sürümleri ve özetleri `requirements/base.txt` içindedir. Arayüz kuralları için ui-skills (MIT) kural seti rehber alındı, sitede kodu yer almaz.
