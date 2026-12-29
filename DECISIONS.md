# Kararlar

Belgelerin açık bırakmadığı ya da iki belge arasında yorum gerektiren yerlerde verilen kararlar. Her biri geri alınabilir.

## Mimari

1. **`core` uygulaması eklendi.** Belgedeki altı modüle ek olarak hata biçimi, oran sınırı, para ve metin yardımcıları, sağlık uçları ve yedek komutları ortak bir uygulamada duruyor. Modüller birbirinin tablosuna servis ve seçiciler üzerinden erişir.
2. **Test çalıştırıcı Django'nun kendisi.** pytest eklenmedi, bağımlılık azaldı. Tarayıcı testleri Django canlı test sunucusu ve Playwright ile çalışır.
3. **İş kuyruğu PostgreSQL tablosu.** `SKIP LOCKED`, 10 dakikalık kira, 1/5/30 dakika aralıkla üç yeniden deneme, sonra kalıcı hata ve yönetici bildirimi. Ayrı kuyruk servisi yok.
4. **Oran sınırı veritabanında sabit pencere.** Tek sunuculu pilot için yeterli, ek servis gerektirmiyor.
5. **Kimlik doğrulama e-postaları eşzamanlı gönderilir.** Gönderim başarısızsa kullanıcı hemen görür ve yeniden isteyebilir. Bildirim özetleri kuyruktan gider.
6. **Yönetim için ikinci adım TOTP (django-otp).** Moderatör ve yönetici kodu girmeden `/yonetim/` altında hiçbir sayfayı açamaz.
7. **Yerel adres 8000.** Caddy 8000'de dinler. Docker'sız çalışmada geliştirme sunucusu aynı portu kullanır.

## Ürün kuralları

8. **Fiyat kıyası satış biçimini de eşler.** 22-Kurallar aynı il, tür, amaç ve ırkı ister. 30-Demo ise S1 için ortancanın 24.000 TL olmasını bekler. Tek tek satılan S2 dahil edilirse ortanca 24.500,50 olur. İkisini bağdaştırmak için kıyas aynı satış biçimindeki (toplu ya da tek tek) ilanlarla yapılır ve ekranda bu yazılır.
9. **İletişim bilgisi içeren ilan onaylanamaz.** Telefon, e-posta, bağlantı ya da ödeme isteği saptanan metinde moderatör yalnız reddedebilir. Satıcı düzeltip yeniden gönderir.
10. **Fiyat uyarısında çift onay.** Satıcı tutarı yeniden yazar, moderatör onay gerekçesi yazar.
11. **Yayındaki ilanı düzenlemek onu taslağa çeker.** Medya değişikliği dahil her düzenleme yeniden inceleme ister. Form bunu kaydetmeden önce söyler.
12. **Hesap kapanınca ilanlar geri çekilir**, konuşmalar salt okunur olur, kamusal profil kapanır.
13. **Askıya alma yalnız yöneticide.** Geri açılan hesabın ilanları kendiliğinden yayına dönmez.
14. **İtiraz kaydı eklendi.** Gizlenen ilanın sahibi itiraz eder. İtirazı, kararı veren kişiden farklı bir yetkili sonuçlandırır.
15. **Açık ilan üst sınırı 30** (yayında ve incelemede olanlar birlikte).
16. **Bildirim konuşma başına tektir.** Yeni mesaj gelince aynı bildirim yeniden okunmamış olur, liste şişmez.
17. **Sonuç yokken “son filtre”**, adres çubuğundaki sıraya göre son filtredir. Bölge kendiliğinden genişletilmez.
18. **Ölçüm, üyeler ve sistem sekmeleri yalnız yöneticiye açık.**
19. **Kart görselleri kırpılmaz** (`object-fit: contain`). Hayvanın tamamı görünür.
20. **Yaş gösterimi yuvarlanmaz.** Tam aya ya da yıla denk gelen değerler ay ya da yıl, diğerleri gün olarak yazılır.

## Veri ve güvenlik

21. **İlçe adları ve koordinatları GitHub'daki açık kaynaklardan alındı**, ayrıntı NOTICE.md'de. Adlar proje sahibinin gösterdiği depodan, koordinatlar MIT lisanslı ve OpenStreetMap kaynaklı bir depodan geldi. Veri körü körüne alınmadı: güncel bir listeyle ve ilçe sınırlarıyla karşılaştırıldı, yanlış ilçeye düşen 7 nokta elle düzeltildi. Yol mesafesi veren depolar lisanssız ya da dış servise bağlı olduğu için alınmadı, mesafe kuş uçuşu kalır.
22. **Demo parolaları üretilir ve bir kez gösterilir.** Depoda ya da dosyada parola yok.
23. **Demo görselleri uygulamanın çizdiği çizimlerdir.** Gerçek fotoğraf ve gerçek kişi verisi kullanılmadı.
24. **HSTS alt alan adlarına ve preload listesine yayılmıyor.** Aynı alan adındaki başka siteleri etkileyebileceği için karar alan adı sahibine bırakıldı.
25. **Yedek biçimi**: `pg_dump` özel biçimi, özel medya ve SHA-256 listesi tek arşivde, OpenSSL AES-256 (PBKDF2, 200.000 tur) ile şifreli. Parola yalnız ortam değişkeninden okunur.
26. **Yüklenen görseller yalnız JPEG, PNG ve WebP olarak çözülür.** Uzantıya değil içeriğe bakılır, dosya adı diske ve komut satırına hiç geçmez.
27. **Pillow 13.0.0 uyarısı (CVE-2026-137940) bağımlılık taramasında bilerek yok sayılıyor.** Düzeltilmiş sürüm yayınlanmadı. Açık `ImageMath` bölme işlemi ve özel hazırlanmış TIFF gerektirir, uygulama ikisini de kullanmıyor. Düzeltme çıkınca Makefile'daki `AUDIT_IGNORE` kaldırılmalı.

## Arayüz kuralları (ui-skills)

28. **Arayüz, proje sahibinin istediği ui-skills kural setine göre gözden geçirildi** (ui-skills 0.2.4: baseline-ui, fixing-accessibility, fixing-metadata, fixing-motion-performance). Uygulananlar: başlıklarda dengeli, paragraflarda düzgün satır kırma; fiyat ve sayılarda eşit genişlikli rakam; kart başlığında iki satır sınırı; sabit katman (z-index) ölçeği; harf aralığı ayarının kaldırılması; her boş durumda tek net eylem; atlanan başlık düzeylerinin giderilmesi; filtre düğmesinde açık/kapalı bilgisi; kapalı gönder düğmesinin nedenine bağlanması; paylaşım kartı etiketleri ve Apple simgesi.
29. **Kural setinin Tailwind, React ve motion kütüphanesi şartları uygulanmadı.** Uygulama sözleşmesi sade CSS ister, Node derlemesi ve SPA yasaktır. Bu kuralların amacı (erişilebilir odak davranışı, animasyon sınırları) sade HTML ve CSS ile karşılandı. Sitede animasyon yoktur.
30. **Geri alınamaz işlemler ayrı onay sayfasıyla sorulur** (satıldı, geri çek, sil). Tarayıcı uyarı kutusu kullanılmaz, JavaScript kapalıyken de çalışır.

## Tasarım ve yasal sayfalar (1.5.0)

31. **Arayüz, proje sahibinin onayladığı tasarım rehberine göre yenilendi.** Beyaz zemin, az kullanılan yumuşak yeşil, çerçevesiz kart, kendi sunucudan gelen Instrument Sans.
32. **Yasal metinlerdeki eksik bilgiler uydurulmaz.** İşletme adı, destek e-postası, barındırma ve e-posta sağlayıcısı ayardan gelir. Yerelde yeri köşeli parantezle görünür, canlıda eksikse uygulama açılmaz.
33. **Koşulların kabulü ile KVKK aydınlatması üyelik formunda ayrıdır.** Aydınlatma için onay istenmez.

## Yapılmayanlar

Belgedeki sınırlar gereği: gerçek ödeme, ücretli servis, dışarıya e-posta ya da mesaj, alan adı ve herkese açık dağıtım yok. 33-SonrakiSurum'daki maddeler bu sürümde yapılmadı.
