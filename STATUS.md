# Durum

Sürüm 1.2.0. Son güncelleme: 29 Aralık 2026.

1.2.0: arayüz ui-skills kurallarına göre gözden geçirildi (DECISIONS.md, madde 28–30).

1.1.0: 81 ilin 973 ilçesi eklendi, her ilde ilan verilebiliyor.

| Aşama | Kapsam | Durum |
|---|---|---|
| A | Proje iskeleti, ayarlar, canlı ortam koruması, hata biçimi, sağlık uçları | Tamam |
| B | Üyelik, e-posta doğrulama, oturum, parola sıfırlama, hesap kapatma, veri indirme | Tamam |
| C | Katalog, ilan formu, medya işleme, durum makinesi, inceleme | Tamam |
| D | Arama, filtreler, mesafe, fiyat kıyası, favori, karşılaştırma, alım talebi ve eşleşme | Tamam |
| E | Mesajlaşma, engel, bildirim, şikâyet, itiraz, işlem kaydı, iş kuyruğu, ölçüm | Tamam |
| F | Docker dosyaları, Makefile, yedek ve geri yükleme, denetimler, belgeler | Tamam, iki madde bu ortamda çalıştırılamadı (aşağıda) |

## Çalıştırılamayanlar

- **Docker imajı derlenemedi.** Çalışma ortamı derleme sırasında Debian paket sunucularına erişime izin vermiyor. `compose.yaml` sözdizimi doğrulandı, ama `make setup`, `make up` ve Docker içindeki diğer hedefler denenmedi. Aynı akış Docker'sız yolla baştan sona çalıştırıldı.
- **WebKit testleri çalıştırılamadı.** Playwright WebKit indirme sunucusu bu ortamdan erişilemiyor. Tarayıcı testleri yalnız Chromium'da çalıştı.

## Açık işler

- İlçe koordinatları: mesafe araması yalnız altı demo ilçesinde çalışıyor. Koordinatlı bir kaynak `import_districts` ile eklenmeli.
- İlçe listesinin kaynağında lisans dosyası yok ve liste 2019 tarihli. Yayın öncesi kullanım izni ve güncellik doğrulanmalı.
- Yayın öncesi işletme bilgileri, kurallar ve kişisel veri metinlerinin yetkili kişi tarafından doğrulanması.
- Docker hedeflerinin ve WebKit testlerinin ağ erişimi olan bir makinede bir kez çalıştırılması.

Ayrıntılı sonuçlar: [RELEASE.md](RELEASE.md).
