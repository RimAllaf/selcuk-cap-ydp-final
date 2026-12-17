# Final Sunum Rehberi (17 Aralık 2026 Perşembe, 10.00 · Oda 407)

Bu rehber, komisyon önünde 5–7 dakikalık akıcı bir canlı demo yapabilmen ve gelebilecek teknik sorulara net yanıt verebilmen için hazırlanmıştır.

---

## 1. Önerilen Canlı Demo Akışı

### A. Öğrenci Rolü (`2022331001` / `Slk!Cap2022#91` — Karima Zoubir)
1. Giriş yap, üstteki **AKTS ilerleme çubuğunu** (`135 AKTS` resmi EE→BM protokolü) ve **Protokol + Seçmeli Yuvalar + Dipnot 1 Muafiyeti** tablosunu göster.
2. **Ders Denemeleri** tablosunda `3301352 İşletim Sistemleri` dersinin **1. Deneme (FF)** ve **2. Deneme (BB)** olarak ayrı ayrı korunduğunu, hiçbir kaydın silinmediğini vurgula.
3. **Ders / Not Bildir** penceresinde harf notu seçildiğinde **resmi transkriptin zorunlu** olduğunu göster.
4. **Belgeler** sekmesinde mevcut bir transkript için **Yeni Sürüm (v2)** yükle; v1'in ve eski inceleme notunun arşivde korunduğunu göster.
5. **Mesajlar** sekmesinden koordinatöre ekli bir mesaj gönder ve **FORM01 Çıktısı Al** butonundan yazdırılabilir resmi formu aç.

### B. Koordinatör Rolü (`koordinator` / `Slk!Koord#2026`)
1. **Öğrenciler** sekmesinde yalnızca kabul edilmiş öğrencilerin takip edildiğini (başvuru değerlendirme olmadığını) ve **CSV Toplu Aktarım** özelliğini göster.
2. **Ders Takibi ve Onaylar** sekmesinde Karima Zoubir'in bekleyen dersini **Onayla & Kilitle** (veya gerekçeli düzeltme iste). Kilitlenen kaydın silinemediğini, yalnızca gerekçeli iptal edilebildiğini göster.
3. **Yönerge Kuralları** sekmesinde (hocanın özellikle istediği kısım!):
   - Mevcut **v1** kurallarının resmi yönerge maddeleriyle tutulduğunu göster.
   - **+ Yeni Yönerge Sürümü Kaydet** ile örneğin ÇAP mezuniyet GANO eşiğini `3.50` yapıp **v2** oluştur.
   - Karima Zoubir için **Aktif Sürümle Kontrol Çalıştır** butonuna bas: yeni kontrolün **v2** ile `UYARI` ürettiğini, ancak önceki döneme ait **v1** kontrolünün hâlâ eski değerlerle bozulmadan durduğunu göster!
4. **Kararlar ve FORM01** sekmesinde Zeynep Karaca'yı (`2023332003`, GANO `2.18 < 2.30`) seçip sistemin ürettiği **Madde 7-(5) kritik uyarısını** göster ("Sistem uyarır, nihai kararı koordinatör gerekçeyle verir").

### C. Bölüm Başkanı Rolü (`baskan` / `Slk!Baskan#2026`)
1. Üstteki **Salt-Okunur İzleme Yetkisi** bandını göster; hiçbir ekle/onayla/sil butonu olmadığını vurgula.
2. **Değiştirilemez İşlem Geçmişi (Denetim İzi)** sekmesinde az önce yaptığın tüm işlemlerin **kim, ne zaman, eski değer → yeni değer ve gerekçe** bilgileriyle kayıtlı olduğunu göster.

### D. Güvenlik Gösterimi (30 saniye)
- Öğrenci oturumundayken adres çubuğuna `/coordinator.html` yaz → kurumsal **HTTP 403 Erişim Yetkiniz Yok** sayfasının geldiğini göster.
- Yanlış şifrelerle 5. denemede hesap kilidini (`HTTP 429`) veya otomatik test çıktısını (`python -m unittest discover -s tests -v`) göster.

---

## 2. Komisyonun Sorabileceği Olası Sorular ve Kısa Cevaplar

- **"Veritabanı yapınız nasıl, neden key/value yerine ilişkisel tablo kullandınız?"**
  → Ara sınavda tek JSON key/value yapısı vardı; finalde 14 tablolu ilişkisel şemaya (`app/db.py`) geçtik. Böylece her ders denemesi ayrı satırda, belge sürümleri `doc_group_id + version_no` ile, yönerge kontrolleri `rule_checks` anlık görüntüsüyle ve denetim izi `audit_logs` içinde birbirini ezmeden tutuluyor. Aynı şema hem SQLite hem PostgreSQL'de çalışıyor.
- **"Yönerge kuralı değişince eski kontroller neden bozulmuyor?"**
  → `rule_versions` tablosunda yeni değişiklik mevcut satırı güncellemez, `version_no + 1` ile yeni satır ekler. `rule_checks` tablosu da kontrol anındaki kuralların kopyasını (`rule_version_snapshot_json`) sakladığı için geçmiş raporlar hep o günkü mevzuatla kalır.
- **"Bölüm başkanının veri değiştirememesi sadece arayüzde mi engelli?"**
  → Hayır, sunucu tarafında (`app/server.py`) tüm `POST`/`PATCH` uç noktalarında `_require_auth(roles={"coordinator"})` gibi rol kontrolü var; Bölüm Başkanı API'ye doğrudan istek atsa bile `HTTP 403` alır.
- **"Yüklenen PDF'in zararlı olup olmadığını nasıl kontrol ediyorsunuz?"**
  → `app/security.py` içindeki `validate_upload` fonksiyonu sadece dosya uzantısına bakmaz; 5 MB boyut sınırı, gerçek dosya başlığı (`%PDF-` ve `%%EOF` veya PNG/JPEG magic bytes) ve `/JavaScript`, `/OpenAction`, `/Launch`, `<script` gibi zararlı kalıpları reddeder. İndirirken de sahiplik kontrolü ve `Content-Disposition: attachment` uygulanır.
- **"CSRF ve kaba kuvvet saldırılarına karşı ne yaptınız?"**
  → Her oturumda benzersiz `csrf_token` üretip tüm yazma isteklerinde `X-CSRF-Token` başlığını `hmac.compare_digest` ile doğruluyoruz. Girişte `LoginRateLimiter` ile 5 hatalı denemede 5 dakikalık hesap kilidi (`429`) ve IP oran sınırı uyguluyoruz. Şifreler ise PBKDF2-HMAC-SHA256 (200.000 iterasyon) ile tuzlu özet olarak tutuluyor.
