# Güvenlik denetimi raporu

Sürüm 1.3.1, 29 Aralık 2026. Denetim yerel geliştirme ortamında, kaynak kod ve çalışan uygulama üzerinde yapıldı. Canlı bir sunucu, alan adı ya da ağ katmanı denetlenmedi, çünkü site henüz yayında değil.

## Sonuç

Kritik ya da yüksek önemde açık bulunmadı. İki orta önemde eksik bulundu ve düzeltildi. Üç düşük önemde konu bilerek açık bırakıldı, aşağıda gerekçeleriyle yazılıdır.

## Yapılan denetimler

| Denetim | Araç ya da yöntem | Sonuç |
|---|---|---|
| Bağımlılık açıkları | pip-audit, özet doğrulamalı | 1 bilinen açık (Pillow, düzeltmesi yok), başka yok |
| Statik kod taraması | bandit, ruff güvenlik kuralları | Gerçek bulgu yok. İşaretlenen 20 satır elle incelendi (sabit argümanlı alt süreçler, sabit tablo adları) |
| Gizli anahtar taraması | Depo geçmişi ve dosyalarda desen araması | Kodda parola, anahtar ya da `.env` yok |
| Django yayın denetimi | `check --deploy`, üretim ayarlarıyla | Temiz. Zayıf anahtar, `DEBUG=1` ve `ALLOWED_HOSTS=*` ile başlatma reddediliyor |
| Yetki matrisi | Her yol, girişsiz ve yetkisiz kullanıcıyla denendi | Özel sayfaların tamamı kapalı |
| Başkasının verisine erişim | İlan, medya, konuşma, bildirim, şikâyet | Hepsi 404 dönüyor, veri değişmiyor |
| Yönetim paneli | Üye, ikinci adımı geçmemiş yetkili | Erişemiyor, işlem yapamıyor |
| CSRF | Her yazma yolu, form ve JSON gövdesiyle | Tamamı belirteçsiz isteği reddediyor |
| Enjeksiyon | 14 bozuk girdi, 18 arama parametresi, 5 sayfa | Sunucu hatası yok. SQL yalnız parametreli |
| XSS | Yansıyan ve saklanan girdi, 13 sayfa | Tamamı kaçışlanıyor. CSP satır içi betiğe izin vermiyor |
| Açık yönlendirme | 10 farklı dış adres biçimi | Yalnız yerel yola dönülüyor |
| Alan enjeksiyonu | Kayıt, profil, ilan formlarına `role`, `status`, `owner` | Yok sayılıyor |
| Oturum | Girişte kimlik yenileme, çıkış, parola değişimi, askıya alma | Eski oturum her durumda düşüyor |
| Hesap sızdırma | Giriş ve parola sıfırlama yanıtları | Kayıtlı ve kayıtsız adres için aynı |
| Parola | Zayıf parola, tek kullanımlık bağlantı | Zayıflar reddediliyor, kullanılmış ve eski bağlantı çalışmıyor |
| Dosya yükleme | SVG, HTML, PHP, EXE, GIF, yol kaçışı, boş dosya | Tamamı reddediliyor |
| Fotoğraf gizliliği | Konum ve cihaz bilgisi içeren fotoğraf | Kayıtlı dosyalarda EXIF yok, kaynak dosya siliniyor |
| Güvenlik başlıkları | CSP, çerçeve, içerik türü, yönlendiren, izinler | Sıkı. Üretimde HSTS ve güvenli çerez açık |
| Hata sayfaları | 13 şüpheli adres (`/.env`, `/.git/config`, yol kaçışı) | 404, iç bilgi sızmıyor |
| Loglar | Giriş, kayıt, sıfırlama sırasında log çıktısı | Parola, e-posta ve bağlantı belirteci yazılmıyor |

Bu denetimlerin kalıcı karşılığı `tests/acceptance/test_guvenlik.py` içindeki 28 testtir ve `make test` ile her seferinde çalışır.

## Bulunan ve düzeltilenler

1. **Kayıt ve parola sıfırlama uçlarında adres başına sınır yoktu (orta).** Aynı adresten sınırsız hesap açılabiliyor ve sıfırlama ucu sınırsız çağrılabiliyordu. İkisine de adres başına saatte 10 istek sınırı eklendi.
2. **Video çözücü dosya türüne sabitlenmemişti (orta, derinlemesine savunma).** Yüklemedeki içerik denetimi oynatma listelerini zaten reddediyordu, ancak denetimi aşan bir dosya FFmpeg'e başka dosyaları ya da ağ adreslerini okutabilirdi. Çözücü artık dosyanın gerçek türüne sabit ve yalnız yerel dosya protokolüne izinli.

## Bilerek açık bırakılanlar

1. **Pillow 13.0.0, CVE-2026-137940 (düşük).** Düzeltilmiş sürüm yayımlanmadı. Etki, yalnız JPEG, PNG ve WebP çözülmesi, piksel sınırı ve işlem süresi sınırıyla daraltıldı. Düzeltme çıkınca `requirements/base.txt` güncellenmeli ve `Makefile` içindeki yok sayma kaldırılmalı.
2. **Kayıt sonrası otomatik giriş, adresin kayıtlı olup olmadığını dolaylı gösterir (düşük).** Yanıt aynıdır, ancak kayıtlı adresle denemede oturum açılmaz. Adres başına saatlik sınır toplu denemeyi engeller. Tamamen kapatmak için kayıt sonrası otomatik giriş kaldırılabilir, bu ilk kullanımı zorlaştırır.
3. **Medya işleme için bellek sınırı yok (düşük).** İşlemci süresi ve dosya boyutu sınırlı, bellek sınırı kapsayıcıya bırakıldı. Canlıda `worker` kapsayıcısına bellek sınırı verilmeli.

## Bu ortamda denetlenemeyenler

- Canlı sunucu, TLS sertifikası, güvenlik duvarı, yedeklerin saklandığı yer.
- Docker imajı (burada derlenemedi), bu yüzden imaj taraması yapılmadı.
- Dışarıdan sızma testi ve yük altında hizmet engelleme denemesi.

## Yayın öncesi yapılacaklar

- `SECRET_KEY`, veritabanı parolası ve yedek parolası `make setup` ile sunucuda üretilmeli, başka yerde saklanmamalı.
- `TRUSTED_PROXIES` yalnız Caddy'nin adresini içermeli. Yanlış ayar hız sınırlarını etkisizleştirir.
- Yönetici hesapları için ikinci adım kurulmalı (`make otp`).
- Yayından sonra bağımsız bir sızma testi önerilir.
