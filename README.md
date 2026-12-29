# Haypar

Yetiştirici ile alıcıyı buluşturan canlı hayvan ilan pazarı. Sürüm 1.5.0, yerel teslim.

Haypar yalnız ilan yayınlar. Sitede ödeme alınmaz, kapora tutulmaz, kimlik ya da hayvan sağlığı doğrulanmaz.

## Neler var

- Üyelik, e-posta doğrulama, parola sıfırlama, hesap kapatma ve veri indirme
- Dört adımlı ilan formu: hayvan, fiyat ve yer, anlatım ve medya, kontrol
- Fotoğraf ve video yükleme (karantina, yeniden kodlama, EXIF temizliği, özel saklama)
- Arama ve filtreler, Türkçe duyarlı metin araması, yaklaşık mesafe, benzer ilan fiyat kıyası
- Alım talepleri, talebe uyan ilan eşleşmesi ve teklif
- Site içi mesajlaşma, engelleme, bildirimler, favoriler, karşılaştırma
- İnceleme ve denetim ekranı (iki adımlı giriş), şikâyet, itiraz, değiştirilemez işlem kaydı
- PostgreSQL üstünde iş kuyruğu ve worker, şifreli yedek ve geri yükleme denemesi

Teknoloji: Python 3.12, Django 5.2 LTS, PostgreSQL 16, FFmpeg, Gunicorn, Caddy. Sunucuda üretilen HTML, sade CSS, küçük ES modülleri. Node derlemesi ve ücretli servis yoktur.

## Hızlı başlangıç (Docker)

Önkoşul: Docker Compose ve make.

```sh
make setup          # .env üretir (var olanı ezmez), imajları derler
make up             # web, db, worker, caddy, mailpit. Sağlık denetimini bekler
make migrate        # şema ve başlangıç sözlüğü (iller, türler, ırklar)
make demo           # demo verisi. Parolaları YALNIZ ilk çalıştırmada gösterir
```

- Site: http://localhost:8000
- Yerel e-posta kutusu (Mailpit): http://localhost:8025
- Port doluysa `.env` içinde `HTTP_PORT` ve `PUBLIC_ORIGIN` değerlerini değiştir.

Diğer komutlar:

| Komut | Ne yapar |
|---|---|
| `make test` | Birim, PostgreSQL entegrasyon ve K01–K20 kabul testleri (yalıtılmış test veritabanı) |
| `make e2e` | Gerçek tarayıcı testleri, Chromium ve WebKit. Tek tarayıcı için `make e2e E2E_BROWSERS=chromium` |
| `make check` | Migration farkı, lint, şablon denetimi, statik dosyalar, bağımlılık taraması, dağıtım ayarları |
| `make backup` | Veritabanı ve özel medyanın şifreli yedeği (`backups` birimi) |
| `make restore-test` | Son yedeği geçici, yalıtılmış veritabanına yükleyip doğrular. Canlı veriye dokunmaz |
| `make demo-passwords` | Demo parolalarını yeniden üretip gösterir |
| `make otp user=denetci` | Yönetim girişi için güncel 6 haneli kodu yazdırır (`denetci` ya da `yonetici`) |
| `make down` | Servisleri durdurur. Kalıcı birimler silinmez |

## Docker'sız çalışma

Önkoşul: Python 3.12, PostgreSQL 16 (istemci araçlarıyla), FFmpeg, OpenSSL, make.

```sh
# 1. Veritabanı (bir kez)
sudo -u postgres psql -c "CREATE ROLE haypar LOGIN PASSWORD 'haypar-local' CREATEDB"
sudo -u postgres createdb -O haypar haypar

# 2. Ortam
make local-setup      # .venv, bağımlılıklar, .env
make local-migrate
make local-demo

# 3. İki süreç, iki terminal
make local-up         # http://localhost:8000
make local-worker     # fotoğraf işleme, eşleşme, bildirim, süre dolumu
```

`SMTP_HOST` boşken e-postalar `make local-up` terminaline yazılır. Doğrulama bağlantısını oradan kopyalarsın.

Testler: `make local-test`, `make local-e2e`, `make local-check`, `make local-backup`, `make local-restore-test`.

Tarayıcı testleri için bir kez `.venv/bin/playwright install chromium webkit` gerekir. Playwright indiremiyorsa kurulu bir Chromium `E2E_CHROMIUM_PATH=/yol/chrome` ile gösterilebilir.

## Demo hesapları

`make demo` beş hesap oluşturur ve rastgele parolaları yalnız ilk çalıştırmada terminale yazar. Parolalar hiçbir dosyada tutulmaz.

| E-posta | Rol |
|---|---|
| alici@example.test | Alıcı (T1 alım talebinin sahibi) |
| satici@example.test | Satıcı (S1 ilanının sahibi) |
| komsu@example.test | İkinci satıcı (S2 ve kıyas ilanları) |
| denetci@example.test | Moderatör |
| yonetici@example.test | Yönetici |

Moderatör ve yönetici girişten sonra `/yonetim/` için 6 haneli kod ister. Kodu `make otp user=denetci` verir, ya da `make demo` çıktısındaki anahtarı bir doğrulama uygulamasına ekleyebilirsin.

Demo verisi yalnız `APP_ENV=local` ve `DEMO_ENABLED=1` iken yüklenir. Her sayfada “Demo verisi” bandı görünür. Demo fotoğrafları açık lisanslı örneklerdir (NOTICE.md), gerçek kişi verisi yoktur.

## Ayarlar

Tümü `.env.example` içinde açıklamalıdır.

| Değişken | Açıklama |
|---|---|
| `APP_ENV` | `local` ya da `production` (testler kendiliğinden `test`) |
| `SECRET_KEY` | En az 40 karakter. `make setup` üretir |
| `DATABASE_URL` | `postgresql://kullanici:parola@sunucu:5432/veritabani` |
| `PUBLIC_ORIGIN`, `ALLOWED_HOSTS` | Sitenin adresi ve kabul edilen alan adları |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_TLS`, `FROM_EMAIL` | E-posta gönderimi |
| `SUPPORT_EMAIL`, `SUPPORT_PHONE`, `BRAND_NAME` | İletişim bilgisi ve marka adı |
| `OPERATOR_NAME`, `HOSTING_PROVIDER`, `MAIL_PROVIDER`, `TRANSFER_NOTE` | Yasal metinlerde görünen işletme bilgileri, canlıda zorunlu |
| `MEDIA_ROOT` | Özel medya dizini. Web sunucusundan doğrudan sunulmaz |
| `DEMO_ENABLED` | Demo bandı ve demo komutu |
| `RETENTION_DAYS` | Kapanan hesap verisinin saklanma süresi (gün) |
| `BACKUP_PASSPHRASE`, `BACKUP_DIR` | Yedek şifreleme parolası (en az 16 karakter) ve hedef dizin |
| `LOG_LEVEL`, `TRUSTED_PROXIES`, `HTTP_PORT`, `SITE_ADDRESS` | İsteğe bağlı |

`APP_ENV=production` iken eksik ya da zayıf `SECRET_KEY`, açık `DEBUG`, açık `DEMO_ENABLED`, örnek alan adı ya da örnek e-posta varsa uygulama açılmaz ve nedenini yazar.

## İzleme

- `/health/live`: süreç ayakta mı.
- `/health/ready`: veritabanı, bekleyen migration, medya dizinine yazma ve worker kalp atışı. Dışarıya yalnız 200 ya da 503 döner.
- Yönetici için `/yonetim/?sekme=isler`: 5 dakikadan eski işler, kalıcı başarısız işler, worker kalp atışı, medya diski %80, son 26 saatte yedek yokluğu. Aynı uyarılar saatlik işle loga yazılır ve yöneticilere bildirim olur.
- `python manage.py metrics`: pilot ölçümleri. Demo kayıtları sayılmaz.

## İl ve ilçe verisi

81 il, 973 ilçe ve her ilçenin merkez koordinatı `make migrate` ile gelir. Her ilde ilan verilebilir, “X km içinde” araması ve yarıçaplı alım talebi her ilçede çalışır. Mesafe, ilçe merkezleri arasındaki yaklaşık kuş uçuşu mesafedir, yol mesafesi değildir.

Veri `apps/catalog/data/ilceler.csv` dosyasındadır. Kaynaklar ve lisanslar [NOTICE.md](NOTICE.md) içinde yazılıdır. Koordinatı güncellemek ya da yeni ilçe eklemek için:

```sh
python manage.py import_districts ilceler.csv --source-version kaynak-adi-2027-01
```

CSV sütunları: `province_code,name,lat,lon`. Komut önce `--dry-run` ile denenebilir.

## Dizin yapısı

```
apps/core        ortak altyapı: hata biçimi, oran sınırı, para ve metin yardımcıları, sağlık, yedek
apps/accounts    üyelik ve oturum
apps/catalog     il, ilçe, tür, ırk
apps/listings    ilan, medya, arama, kıyas, eşleşme, demo verisi
apps/messaging   konuşma, mesaj, engel, bildirim
apps/moderation  inceleme, şikâyet, itiraz, işlem kaydı
apps/insights    iş kuyruğu, worker, ölçüm, hız ölçümü
templates, static   HTML şablonları, CSS ve JavaScript
tests/acceptance K01–K20 kabul testleri
tests/e2e        gerçek tarayıcı testleri, erişilebilirlik ve görsel kanıt
ops              Caddy, giriş betiği, .env üretici
docs/kanit       ekran görüntüleri ve hız ölçümü çıktısı
```

Diğer belgeler: [docs/GUVENLIK.md](docs/GUVENLIK.md) güvenlik denetimi, [NOTICE.md](NOTICE.md) veri kaynakları, [RELEASE.md](RELEASE.md) teslim raporu, [DECISIONS.md](DECISIONS.md) verilen kararlar, [STATUS.md](STATUS.md) aşama durumu.
