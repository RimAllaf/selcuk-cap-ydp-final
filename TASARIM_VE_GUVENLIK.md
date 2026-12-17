# Mimari, Veri Modeli ve Güvenlik Tasarım Açıklaması

## 1. Sistem Mimarisi

Uygulama, harici web çerçevesi bağımlılığı olmaksızın **Python 3.12+ standart kütüphanesi** (`http.server.ThreadingHTTPServer`, `sqlite3`, `hashlib`, `hmac`, `secrets`, `email.parser`) ve canlı ortamda PostgreSQL bağlantısı için `psycopg v3` üzerine kurulmuş katmanlı bir mimariye sahiptir:

```text
[ Tarayıcı İstemcisi (HTML5 + Kurumsal CSS + Harici Vanilla JS) ]
        │  HTTPS/HTTP + HttpOnly Cookie + X-CSRF-Token + SSE (/api/events)
        ▼
[ app/server.py ]  ──► Sunucu Tarafı Oturum, RBAC, CSRF, 403/404, Statik Beyaz Liste
        │
        ├──► [ app/security.py ]  PBKDF2 Hash, Oran Sınırı/Hesap Kilidi, Magic-Byte & PDF Tarama, Audit Log
        ├──► [ app/rules.py ]     Sürümlü Yönerge Kural Motoru ve Akademik Özet Hesaplayıcı
        ├──► [ app/seed.py ]      Resmi Müfredat, EE->BM 135 AKTS Protokolü, YDP Havuzu, v1 Kurallar
        └──► [ app/db.py ]        SQLite (Yerel) / PostgreSQL (Render + Neon) Ortak Veri Katmanı
```

### Temel Tasarım İlkeleri
- **Tek Doğruluk Kaynağı (Sunucu):** Tüm rol yetkileri, ders kilitleri, transkript zorunluluğu ve dosya güvenlik denetimleri sunucu tarafında uygulanır.
- **Hiçbir Kayıt Silinmez (Zero-Delete / Append-Only):** HTTP `DELETE` metodu `405` ile kapalıdır. Dersler ve kararlar yalnızca gerekçeli `IPTAL_EDILDI` durumuna alınır; katalog dersleri pasife çekilir; belge sürümleri arşivlenir; mesajlar ve `audit_logs` yalnızca eklenebilir.
- **Sürümlü Yönerge ve Korunan Tarihçe:** Sayısal kurallar koda gömülü değildir. Yeni bir yönerge sürümü kaydedildiğinde önceki sürüm arşivlenir ve `rule_checks` tablosundaki eski kontroller kendi `rule_version_snapshot_json` anlık görüntüleriyle bozulmadan kalır.

### Kullanılan Teknolojiler

| Katman | Teknoloji | Kullanım Amacı ve Seçim Gerekçesi |
| --- | --- | --- |
| **Arka Plan (Backend)** | Python 3.12 standart kütüphanesi (`http.server`, `sqlite3`, `hashlib`, `hmac`, `secrets`, `json`) | Dış framework bağımlılığını ve güvenlik açığı yüzeyini en aza indirmek, oturum/RBAC/CSRF akışını doğrudan yönetmek |
| **Ön Yüz (Frontend)** | HTML5, CSS3, saf JavaScript (Vanilla JS, `fetch` API, SSE) | Derleme aracı gerektirmeyen, hafif, kurumsal ve CSP (`script-src 'self'`) uyumlu arayüz |
| **Veritabanı** | SQLite (`WAL` + `PRAGMA foreign_keys=ON`) ve PostgreSQL (`psycopg[binary] >= 3.2`) | Yerel/Docker ortamında sıfır kurulumla kalıcı çalışma; canlı sunucuda (Render + Neon) `DATABASE_URL` ile kurumsal PostgreSQL desteği |
| **Konteyner & Dağıtım** | Docker (`python:3.12-slim`), Docker Compose, `HEALTHCHECK` (`/health`), `render.yaml` | Temiz ortamda tek komutla tekrarlanabilir kurulum ve canlı bulut dağıtımı |
| **Otomatik Testler** | Python `unittest` (`tests/test_suite.py`) | 6 kapsamlı fonksiyonel ve `SEC-01..SEC-14` güvenlik testini harici araçsız otomatik doğrulama |

---

## 2. İlişkisel Veri Modeli (14 Tablo)

| Tablo | Amaç |
| --- | --- |
| `users` | Kullanıcı kimlikleri, PBKDF2 şifre özetleri ve roller (`coordinator`, `chair`, `student`) |
| `sessions` | Sunucu tarafı oturum token'ları, `csrf_token`, süre sonu (`8 saat`) ve IP bilgisi |
| `curriculum_versions` | Senato referanslı müfredat sürümleri |
| `catalog_courses` | Müfredat sürümüne bağlı zorunlu/teknik seçmeli ders havuzu (silinmez, pasife alınır) |
| `protocol_items` | Resmi ÇAP protokolü (28 satır, 8 seçmeli yuva, 8 dipnot muafiyeti, 135 AKTS) ve YDP havuzu |
| `students` | Kabul edilmiş ÇAP/YDP öğrencileri, anadal GANO, düşüş/ders almama sayaçları ve kayıt durumu |
| `rule_versions` | ÇAP ve YDP için sürümlü sayısal kurallar, yürürlük tarihi, Senato ve madde referansları |
| `rule_checks` | Öğrencinin dönemsel yönerge değerlendirme sonuçları ve o anki kural anlık görüntüsü |
| `student_course_attempts` | Her ders denemesi ayrı satır (`attempt_no`), harf notu, dipnot muafiyeti, transkript bağı ve onay/kilit durumu |
| `documents` | `doc_group_id` ve `version_no` ile sürümlemeli belgeler (BLOB/BYTEA içerik + SHA-256) |
| `document_requests` | Koordinatörün öğrenciden talep ettiği ek belgeler ve karşılama durumu |
| `messages` | Silinemez öğrenci–koordinatör yazışmaları, okundu bilgisi ve belge eki referansı |
| `decisions` | Mezuniyet, Yan Dal Sertifikası, Kayıt Silme, Dondurma ve Ayrılma kararları |
| `audit_logs` | Değiştirilemez işlem geçmişi (tarih TR, aktör, rol, işlem, öğrenci, eski değer, yeni değer, gerekçe, IP) |

---

## 3. Rol Yetki Matrisi

| İşlem / Kaynak | Öğrenci | Koordinatör | Bölüm Başkanı |
| --- | :---: | :---: | :---: |
| Kendi öğrenci dosyası / FORM01 | Oku | Oku / Yaz | Oku (Salt-Okunur) |
| Başka öğrencinin dosyası / belgesi | **403 Engelli** | Oku / Yaz | Oku (Salt-Okunur) |
| Ders/not bildirimi (transkript zorunlu) | Kendi için (`ONAY_BEKLIYOR`) | Gerekçeli ekle / muafiyet / geriye dönük | **403 Engelli** |
| Onaylı ve kilitli dersi değiştirme | **409 Engelli** | Yalnızca gerekçeli iptal | **403 Engelli** |
| Yönerge kural sürümü güncelleme | **403 Engelli** | Yeni sürüm ekler | Oku (Salt-Okunur) |
| Belge yükleme / yeni sürüm | Kendi dosyasına | Tüm öğrencilere | **403 Engelli** |
| Ek belge talebi ve belge inceleme | Talebi yanıtlar | Oluşturur / Onaylar / Reddeder | Oku (Salt-Okunur) |
| Mesajlaşma (kalıcı + ekli) | Kendi yazışmasına yazar | Tüm öğrencilerle yazar | Oku (Salt-Okunur) |
| Mezuniyet / Sertifika / Kayıt Silme kararı | Kendi kararını görür | Kaydeder / Gerekçeli iptal eder | Oku (Salt-Okunur) |
| Değiştirilemez İşlem Geçmişi (`audit_logs`) | **403 Engelli** | Oku | Oku |

---

## 4. Alınan Güvenlik Önlemleri

1. **Parola Güvenliği:** Zayıf şifreler kaldırıldı; tüm şifreler `PBKDF2-HMAC-SHA256` (200.000 iterasyon + 16 bayt rastgele tuz) ile saklanır ve `hmac.compare_digest` ile sabit zamanlı doğrulanır.
2. **Oturum ve Çerez Güvenliği:** `secrets.token_urlsafe(32)` ile sunucu tarafı oturum; `HttpOnly; SameSite=Strict; Path=/` (HTTPS altında `+ Secure`) bayrakları; çıkışta veritabanından oturum silme ve `Max-Age=0` çerez temizliği.
3. **CSRF Koruması:** Her oturuma özgü `csrf_token` üretilir; tüm durum değiştiren `POST`/`PATCH` isteklerinde `X-CSRF-Token` başlığı zorunludur.
4. **Kaba Kuvvet (Brute-Force) Koruması:** 5 ardışık hatalı girişte ilgili hesap 5 dakika süreyle kilitlenir (`HTTP 429`); ayrıca IP başına dakikada en fazla 30 giriş denemesi sınırı uygulanır.
5. **Yetkisiz Erişim Yönetimi:** Sayfa adresini bilen yetkisiz kullanıcılar (örn. öğrencinin `/coordinator.html` açması) ham hata veya sessiz yönlendirme yerine kurumsal **HTTP 403 Erişim Yetkiniz Yok** yanıtı alır.
6. **Dosya Güvenlik Denetimi:** Uzantı beyaz listesi (`.pdf`, `.png`, `.jpg`, `.jpeg`), 5 MB boyut sınırı, gerçek dosya başlığı (**magic bytes**: `%PDF-` + `%%EOF`, PNG/JPEG imzaları), zararlı içerik taraması (`/JavaScript`, `/JS`, `/Launch`, `/OpenAction`, `/EmbeddedFile`, `<script`, `<?php`), rastgele saklama adı, `Content-Disposition: attachment` ve sahiplik bazlı indirme yetkisi.
7. **XSS ve Bilgi Sızıntısı Önlemi:** Katı `Content-Security-Policy` (`script-src 'self'`, sıfır satır içi JS/handler), tüm istemci çıktılarında `esc()` HTML kaçışı, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`; sunucu hatalarında yığın izi (stack trace) dışarı verilmez.
8. **Statik Dosya İzolasyonu:** Halka açık mevzuatlar `/public_docs/` altından sunulur; kaynak kod (`.py`), veritabanı (`/data/`) ve gizli dosyalar statik beyaz liste dışında bırakılarak engellenmiştir.

---

## 5. Yerel Test Ortamında Planlanan ve Uygulanan Sızma Testi Senaryoları

Tüm güvenlik testleri `tests/test_suite.py` altında otomatikleştirilmiştir (yalnızca yerel test ortamında çalıştırılır):

| Test ID | Senaryo | Beklenen ve Uygulanan Sonuç |
| --- | --- | --- |
| `SEC-01` | Giriş yapmadan `/coordinator.html` ve `/api/overview` erişimi | Sayfa girişe yönlendirilir (`302`), API `401` döner |
| `SEC-02` | Öğrenci oturumuyla `/coordinator.html` ve `/api/audit-logs` erişimi | Kurumsal `403 Erişim Yetkiniz Yok` sayfası ve `403` JSON |
| `SEC-03` | IDOR: Öğrenci A'nın, Öğrenci B'nin profili (`/api/students/2022332002`) ve belgesini indirme girişimi | Sunucu sahiplik kontrolü ile `403` engeli |
| `SEC-04` | Bölüm Başkanı oturumuyla öğrenci ekleme veya mesaj gönderme girişimi | Salt-okunur rol denetimi ile `403` engeli |
| `SEC-05` | Kayıt silme (`DELETE`) isteği | `405 Method Not Allowed` ile tamamen kapalı |
| `SEC-06` | Eksik veya sahte `X-CSRF-Token` ile `POST` isteği | `403` CSRF doğrulama reddi |
| `SEC-07` | Aynı hesaba 5 ardışık hatalı şifre denemesi | 5. denemede `429` ile hesap 5 dk kilitlenir, olay `audit_logs`'a işlenir |
| `SEC-08` | `.pdf` uzantılı düz metin dosya ve `/JavaScript (alert(1))` içeren zararlı PDF yükleme | Magic-byte ve içerik taraması ile `400` reddi |
| `SEC-09` | Kaynak kod ve veritabanı sızıntı denemesi (`/server.py`, `/app/server.py`, `/data/cap_ydp.sqlite3`, `/../server.py`) | Statik beyaz liste ile `404` engeli |
| `SEC-10` | Transkript olmadan dönem sonu notu gönderme, `EK_BELGE` türünü transkript yerine kullanma ve kilitli dersi öğrenci tarafında değiştirme | Sunucu iş kuralı ile `400` / `409` reddi |
| `SEC-11` | `resubmit` IDOR: Öğrenci A'nın düzeltme gönderiminde Öğrenci B'nin transkript belge kimliğini kullanma girişimi | Sunucu sahiplik ve tür doğrulaması ile `403` engeli |
| `SEC-12` | Kilitli (`ONAYLI_KILITLI`) belgenin üzerine öğrenci yeni sürüm yükleme veya koordinatör yeniden ret girişimi | Belge kilidi ile `409` reddi (yalnızca gerekçeli iptal serbest) |
| `SEC-13` | Desteklenmeyen HTTP `PUT` / `OPTIONS` yöntemi, program türüne aykırı karar (`ÇAP↔YDP`) ve çift aktif nihai karar girişimi | Ham `501` yerine temiz JSON `405`; mantık ihlalinde `400` / `409` reddi |
| `SEC-14` | Başka öğrencinin belge grubu/talebiyle yükleme (`doc_group_id`/`request_id` IDOR), zayıf şifre ve sınır dışı GANO gönderimi | Sahiplik kontrolü ile `403`, şifre/GANO doğrulamasıyla `400` reddi |

---

## 6. Otomatik Testler ve Test Sonuçları

Uygulama hem **yerel Python ortamında** hem de **temiz Docker konteyneri içinde** (`docker run --rm -v "${PWD}/tests:/app/tests:ro" selcuk-cap-ydp-takip:final python -m unittest discover -s tests -v`) çalıştırılarak doğrulanmıştır:

| Test Metodu (`tests/test_suite.py`) | Doğrulanan Kapsam | Sonuç |
| --- | --- | :---: |
| `test_01_health_and_public_vs_protected_static` | `/health` JSON yanıtı, halka açık mevzuat erişimi, kaynak/DB/path-traversal sızıntı engeli (`404`), girişsiz API (`401`) ve sayfa (`302`) | **BAŞARILI (OK)** |
| `test_02_rbac_and_403_page_and_chair_readonly` | Öğrencinin koordinatör sayfasına/başka öğrenciye/audit loga erişim engeli (`403`), Bölüm Başkanı salt-okunur engeli (`403`), `DELETE` (`405`) | **BAŞARILI (OK)** |
| `test_03_csrf_and_lockout_security` | Geçersiz/eksik `X-CSRF-Token` reddi (`403`) ve 5 ardışık hatalı girişte hesap kilidi (`429`) | **BAŞARILI (OK)** |
| `test_04_malicious_upload_blocked_and_versioned_upload_works` | Sahte PDF ve `/JavaScript` içeren zararlı PDF reddi (`400`), temiz PDF `v1 -> v2` sürümleme (`201`) ve çapraz öğrenci indirme IDOR engeli (`403`) | **BAŞARILI (OK)** |
| `test_05_versioned_rules_preserve_history_and_transcript_mandatory` | Transkriptsiz harf notu reddi (`400`), `v1 -> v2` kural sürümleme (`201`), yeni uyarının üretilmesi ve eski `v1` kaydının korunması | **BAŞARILI (OK)** |
| `test_06_extended_security_and_business_logic` | `PUT`/`OPTIONS` (`405`), `EK_BELGE` transkript reddi (`400`), `resubmit`/`doc_group_id` IDOR (`403`), kilitli belge (`409`), `ÇAP↔YDP` aykırı/çift karar (`400`/`409`), GANO/zayıf şifre (`400`), CSV aktarımı (`200`) | **BAŞARILI (OK)** |

- **Toplam Test Sonucu:** `Ran 6 tests in 1.215s (Docker) / 2.121s (Yerel) — OK` (6/6 başarı, 0 hata).
- **Ek Doğrulamalar:** Temiz imaj derlemesi (`docker build --no-cache`), `/health` sağlık kontrolü (`"status": "healthy"`, `"database_connected": true`) ve konteyner yeniden başlatma sonrası veri kalıcılığı (`./data` hacmi) doğrulandı.

---

## 7. Gereksinimlerin Karşılanma Tablosu

| # | Gereksinim | Nasıl Karşılandı? | İlgili Dosya / Modül |
| :---: | --- | --- | --- |
| **G-01** | Yalnızca kabul edilmiş ÇAP ve YDP öğrencilerinin takibi (başvuru/seçim yapılmaz) | Sistem kabul edilmiş öğrencileri tek tek veya CSV ile kaydeder; başvuru değerlendirme akışı dışarıda tutulmuştur. | `app/server.py`, `coordinator.html` |
| **G-02** | 3 rol ve katı yetki ayrımı (Öğrenci, Koordinatör, Bölüm Başkanı) | Sunucu tarafında `_require_auth` ve `_can_access_student` ile rol/sahiplik kontrolü; Bölüm Başkanı tüm yazma uçlarında `HTTP 403` ile salt-okunurdur. | `app/server.py`, `chair.html`, `student.html` |
| **G-03** | ÇAP (135 AKTS protokol, 8 seçmeli yuva, 8 dipnot muafiyeti) ve YDP (30 AKTS / en az 6 ders havuzu) desteği | Resmi EE→BM 135 AKTS protokolü ve YDP ders havuzu veritabanına aktarılmış, her iki program için ayrı hedef ve rozet mantığı uygulanmıştır. | `app/seed.py`, `app/rules.py`, `static/js/*.js` |
| **G-04** | Ders denemelerinin silinmemesi ve onaylı kayıt kilidi | Her ders alışı `attempt_no` ile ayrı satırda tutulur (`FF` silinmez); onaylanan ders kilitlenir, yalnızca gerekçeli iptal yapılabilir. | `app/db.py`, `app/server.py` |
| **G-05** | Dönem sonu notu için resmi transkript PDF zorunluluğu ve belge sürümleme | Transkript seçilmeden veya `EK_BELGE` türüyle harf notu gönderimi `400` ile reddedilir; belgeler `doc_group_id` + `version_no` ile sürümlenir ve onaylı belge kilitlenir (`409`). | `app/server.py`, `app/security.py` |
| **G-06** | Sürümlü yönerge kuralları (`v1 -> v2`) ve geçmişin korunması | Sayısal eşikler `rule_versions` tablosunda JSON olarak tutulur; yeni sürüm eklendiğinde geçmiş `rule_checks` kayıtları kendi `rule_version_snapshot_json` görüntüsüyle bozulmadan kalır. | `app/rules.py`, `app/db.py`, `coordinator.html` |
| **G-07** | Otomatik yönerge uyarıları ve karar doğrulaması | ÇAP (`2.72`/`2.50`, 2 dönem ders almama, `DONDURULDU` istisnası) ve YDP (`2.30`/`2.00`, 30 AKTS) kuralları otomatik uyarı üretir; program türüne aykırı veya çift aktif kararlar engellenir. | `app/rules.py`, `app/server.py` |
| **G-08** | Kalıcı mesajlaşma, ek belge talebi ve FORM01 çıktısı | Ekli kalıcı öğrenci–koordinatör yazışması, ek belge talep/yanıt akışı ve yazdırılabilir resmi `FORM01` çıktısı mevcuttur. | `app/server.py`, `print-form01.html` |
| **G-09** | Değiştirilemez işlem geçmişi (Audit Log) | Tüm kritik işlemler tarih-saat (TR), aktör, rol, eski/yeni değer, gerekçe ve IP ile `audit_logs` tablosuna yazılır; HTTP `DELETE` kapalıdır (`405`). | `app/security.py`, `app/db.py` |
| **G-10** | Kurumsal güvenlik (PBKDF2, CSRF, Brute-Force, Güvenli PDF, CSP, IDOR) | Tüm güvenlik katmanları sunucu tarafında zorunlu tutulmuş ve 14 sızma testi senaryosu (`SEC-01..SEC-14`) otomatik test paketine bağlanmıştır. | `app/security.py`, `tests/test_suite.py` |
| **G-11** | Docker paketleme, temiz ortam testi ve bulut canlı dağıtımı | `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `/health` `HEALTHCHECK` ve `render.yaml` (PostgreSQL `DATABASE_URL`) ile hem yerel Docker hem Render canlı ortamı desteklenir. | `Dockerfile`, `docker-compose.yml`, `render.yaml` |
