# Teslim raporu

| | |
|---|---|
| Sürüm | 1.5.0. 1.1.0: 81 ilin 973 ilçesi eklendi. 1.2.0: arayüz ui-skills kurallarına göre gözden geçirildi. 1.3.0: ilçe koordinatları eklendi. 1.3.1: güvenlik denetimi, rapor `docs/GUVENLIK.md`. 1.4.0: ad Haypar oldu. 1.5.0: yeni tasarım ve yasal sayfalar |
| Tarih | 29 Aralık 2026 |
| Yayın kararı | **Yerel teslim.** Herkese açık dağıtım yapılmadı, yetki varsayılmadı |
| Çalışan adres | http://localhost:8000 (yerel) |

## Tamamlanan modüller

Üyelik ve oturum, katalog, ilan formu ve medya, inceleme, arama ve filtreler, fiyat kıyası, favori ve karşılaştırma, alım talebi ve eşleşme, mesajlaşma ve bildirim, şikâyet ve itiraz, yönetim ekranı, iş kuyruğu ve worker, ölçüm, yedek ve geri yükleme denemesi.

## Test sonuçları

Ortam: Linux x86_64, 4 çekirdek, Python 3.12.3, PostgreSQL 16.16, Django 5.2, Chromium (Playwright). Docker'sız yol.

| Küme | Komut | Geçti | Kaldı | Çalıştırılamadı |
|---|---|---|---|---|
| Birim ve PostgreSQL entegrasyon | `make local-test` (apps) | 131 | 0 | 0 |
| Kabul K01–K20 | `make local-test` (tests.acceptance) | 25 | 0 | 0 |
| Güvenlik denetimi | `make local-test` (tests.acceptance.test_guvenlik) | 28 | 0 | 0 |
| Gerçek tarayıcı, Chromium | `make local-e2e E2E_BROWSERS=chromium` | 13 | 0 | 0 |
| Gerçek tarayıcı, WebKit | `make local-e2e E2E_BROWSERS=webkit` | 0 | 0 | 13 |
| **Toplam** | | **197** | **0** | **13** |

K01–K20 satırlarının her biri ayrı kimlikli testtir (`tests/acceptance/test_kabul.py`, sınıflar `K01`…`K20`). K02, K03, K04, K07, K10, K18, K19 ve K20 ayrıca gerçek tarayıcıda da denenir (`tests/e2e/test_tarayici.py`, `test_t_k…`). K18 üç ayrı tarayıcı oturumuyla (satıcı, alıcı, bağımsız moderatör) ve bir anonim ziyaretçiyle baştan sona çalışır.

Tarayıcıda ayrıca denenenler: yalnız klavyeyle form gönderme ve hata özetine odak, filtre çekmecesinde odak tuzağı ve Escape, geri dönüşte filtrelerin korunması, ağ kesilince mesajın kaybolmaması ve yeniden denemede tek kayıt, JavaScript kapalıyken arama ve dosya yükleme, çift tıklamada tek mesaj.

### Diğer denetimler

| Denetim | Sonuç |
|---|---|
| `make local-check`: migration farkı, Django denetimi, 43 şablon, ruff, statik dosyalar, `check --deploy` | Geçti |
| Bağımlılık taraması (pip-audit) | 1 bulgu, bilerek yok sayıldı (aşağıda) |
| Erişilebilirlik (axe-core), 23 sayfa × 2 genişlik = 46 görünüm | Ciddi ya da kritik bulgu 0 |
| Yatay taşma, 320 / 390 / 768 / 1440 px, 84 sayfa görünümü | Taşma 0 |
| `make local-backup` ve `make local-restore-test` | Geçti: 66 kayıt ve 184 medya dosyası doğrulandı, yanlış parola reddedildi |
| Canlı ortam koruması (eksik sır, açık demo ya da debug, örnek alan adı) | Testle doğrulandı, uygulama açılmıyor |

### Hız ölçümü

Gerçek ölçümdür, hedef değildir. Hedef p95 500 ms ve sayfa başına en çok 15 SQL sorgusuydu.

| | |
|---|---|
| Veri | 10.027 yayında ilan (10.000 sentetik + demo) |
| Sunucu | Gunicorn, 2 işçi, aynı makinede PostgreSQL 16.16 |
| İstek | Isınmadan sonra 100 arama isteği, dört farklı sorgu sırayla |
| Ortanca | 34,3 ms |
| p95 | **72,4 ms** |
| En yavaş | 95,5 ms |
| Sonuç sayfası SQL sorgusu | **4** (dört sorguda da) |

Ölçüm tek istemciyle, ağ gecikmesi olmadan yapıldı. Sentetik ilanların fotoğrafı yoktur. Ham çıktı: `docs/kanit/hiz-olcumu.json`. Yeniden üretmek için: `python manage.py perf --seed 10000` ve `python manage.py perf --measure http://127.0.0.1:8000`.

## Mobil ekran kanıtları

`docs/kanit/ekran/` altında 84 tam sayfa görüntüsü var. Ad biçimi `sayfa-genişlik.png`.

- Dört genişlikte (320, 390, 768, 1440): ana sayfa, sonuç, boş sonuç, detay, talepler, talep detayı, giriş, kayıt, karşılaştırma, güvenlik, formun dört adımı, ilanlarım, hesabım, sohbet, mesajlar, bildirimler.
- 390 ve 1440'ta: yönetim, inceleme, işlem geçmişi, ölçüm.

Örnekler: `ana-sayfa-390.png`, `sonuc-390.png`, `detay-390.png`, `form-3-anlatim-390.png`, `sohbet-390.png`. Görüntüler testle üretilir, `make local-e2e` her çalıştığında `var/ekran-goruntuleri/` altına yeniden yazılır.

## Çalıştırılamayanlar

1. **Docker hedefleri** (`make setup`, `up`, `migrate`, `demo`, `test`, `e2e`, `check`, `backup`, `restore-test`, `down`). İmaj derlemesi `apt-get` adımında durdu, çünkü çalışma ortamı Debian paket sunucularına erişime izin vermiyor. Doğrulananlar: `docker compose config` hatasız, aynı komutların Docker'sız karşılıkları (`local-*`) çalıştı. Doğrulanmayanlar: imajın derlenmesi, servislerin birlikte ayağa kalkması, Caddy ve Mailpit bağlantısı.
2. **WebKit tarayıcı testleri.** Playwright WebKit indirilemedi. 13 tarayıcı testi WebKit'te çalışmadı. Safari'ye özgü bir sorun varsa bu teslimde görülmemiş olabilir.

## Bilinen sorunlar

- **İlçe adlarının lisansı belirsiz.** Adların alındığı depoda lisans dosyası yok. Koordinatlar MIT lisanslı ve OpenStreetMap kaynaklıdır, sitede atıf gösterilir. Ayrıntı NOTICE.md'de.
- **Koordinatlar ilçe merkezidir ve yaklaşıktır.** 973 noktanın 7'si kaynakta yanlıştı ve elle düzeltildi. Denetimden kaçan küçük sapmalar olabilir.
- **Pillow 13.0.0, CVE-2026-137940.** Düzeltilmiş sürüm henüz yok. Açık `ImageMath` bölme işlemi ve özel TIFF gerektirir. Uygulama `ImageMath` kullanmıyor ve yalnız JPEG, PNG, WebP çözüyor. Taramada bu kayıt bilerek yok sayılıyor (`Makefile`, `AUDIT_IGNORE`). Düzeltme çıkınca güncellenmeli.
- **Sohbet yeni mesajı 10 saniyede bir sorar.** Anlık değildir. Sekme arka plandayken sorgu durur.
- **Mesafe yaklaşıktır.** İlçe merkezleri arasındaki kuş uçuşu mesafedir, yol mesafesi değildir. Ekranda “yaklaşık” yazar.
- **Kart ve listede yaş birimi karışık görünebilir** (örneğin “400 gün – 20 ay”). Değerler doğrudur, yalnız tam aya denk gelen uç ay olarak yazılır.

## Gerçek servis gereksinimleri

Yayına çıkmadan önce işletmenin sağlaması gerekenler. Hiçbiri varsayılmadı ve satın alınmadı.

- Alan adı ve sunucu, `PUBLIC_ORIGIN`, `ALLOWED_HOSTS`, `SITE_ADDRESS`
- E-posta gönderim hesabı (`SMTP_*`, `FROM_EMAIL`) ve destek adresi (`SUPPORT_EMAIL`)
- İşletme adı, adresi ve iletişim bilgisi. Şu an İletişim sayfası “henüz tanımlanmadı” der
- Yayın kuralları, gizlilik ve kişisel veri metinlerinin hukuki doğrulaması, saklama süresi kararı
- Canlı hayvan ilanına ilişkin izin ve yükümlülüklerin doğrulanması
- İlçe listesinin kullanım izninin doğrulanması
- Şifreli yedeklerin aktarılacağı ayrı depo ve yedek parolasının güvenli saklanması
- Şikâyet ve itirazları inceleyecek en az iki yetkili (itirazı kararı verenden farklı kişi inceler)

## Yayın kararı

Yerel teslim. Uygulama yerelde çalışır durumda ve testleri geçiyor. Herkese açık yayın için yukarıdaki gereksinimler, Docker hedeflerinin ve WebKit testlerinin ağ erişimi olan bir makinede çalıştırılması gerekir.
