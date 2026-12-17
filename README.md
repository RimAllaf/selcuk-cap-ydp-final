# Selçuk Üniversitesi ÇAP / YDP Öğrenci Takip Otomasyonu (Final Sürümü)

Selçuk Üniversitesi Teknoloji Fakültesi Bilgisayar Mühendisliği Bölümü **Çift Anadal (ÇAP)** ve **Yan Dal (YDP)** programlarına **kabul edilmiş** öğrencilerin ders, protokol, muafiyet, belge, yazışma, sürümlü yönerge kuralları ve karar süreçlerini takip eden tam yığın (full-stack) web uygulamasıdır.

---

## 1. Kapsam ve Rol Yetkileri

- **Koordinatör (`coordinator`):** Kabul edilmiş öğrencileri kaydeder (tek tek veya CSV ile toplu aktarım), müfredat/katalog ve protokol derslerini yönetir, ders/not/belge onay-ret-düzeltme-iptal işlemlerini yapar, sürümlü yönerge kurallarını günceller, ek belge ister, kalıcı mesajlaşır, mezuniyet/sertifika/kayıt silme kararlarını kaydeder ve değiştirilemez işlem geçmişini inceler.
- **Öğrenci (`student`):** Yalnızca kendi kayıtlarını görür; protokol ders planını ve her denemeyi ayrı izler, ders/not bildirir (dönem sonu notu için resmi transkript zorunludur), sürümlemeli belge yükler, ek belge taleplerini yanıtlar, koordinatörle ekli ve kalıcı mesajlaşır, FORM01 çıktısı alır.
- **Bölüm Başkanı (`chair`):** **Yalnızca salt-okunur (read-only)** izleme yetkisine sahiptir. Tüm öğrenci dosyalarını, yönerge kontrollerini, belge arşivini, yazışmaları, kararları ve değiştirilemez işlem geçmişini görüntüler; sunucu tarafında hiçbir veriyi değiştiremez (`HTTP 403`).

> Sistemde başvuru değerlendirme veya öğrenci seçimi yapılmaz; yalnızca kabul edilmiş öğrenciler takip edilir.

---

## 2. Docker ile Kurulum, Çalıştırma ve Temiz Ortam Testi

Uygulama `python:3.12-slim` tabanlı Docker imajı ile yerel Python kurulumu gerekmeksizin tamamen izole ve temiz bir ortamda çalıştırılabilir. İmaj içerisinde dahili `/health` sağlık kontrolü (`HEALTHCHECK`) tanımlıdır.

### Gereksinimler ve Test Edilen Docker Ortam Bilgileri

| Bilgi | Değer |
| --- | --- |
| **Docker Desktop / Engine Sürümü** | Docker Desktop `4.102.0` · Docker Engine `29.10.1` · Docker Compose `v2` |
| **Test Edilen İşletim Sistemi / Ortam** | Windows 11 + WSL2 (Linux konteyner motoru) |
| **Konteyner Baz İmajı** | `python:3.12-slim` (oluşan imaj: `selcuk-cap-ydp-takip:final`, ~203 MB) |
| **Port Eşlemesi** | `8080:8080` (`http://localhost:8080`, sağlık kontrolü: `http://localhost:8080/health`) |
| **Kalıcı Veri Depolama** | `./data:/app/data` (yerel SQLite hacmi) veya `DATABASE_URL` (PostgreSQL) |
| **Sağlık Kontrolü (`HEALTHCHECK`)** | Her 30 sn'de bir `/health` ucu doğrulanır (`"status": "healthy"`, `"database_connected": true`) |

- **Gereksinim:** **Docker Desktop** (Windows/macOS) veya **Docker Engine + Docker Compose v2** (Linux)

### Seçenek A: Docker Compose ile Tek Komutta Başlatma (Önerilen)

Proje kök dizininde bir terminal (PowerShell / Bash) açın ve çalıştırın:

```bash
docker compose up --build -d
```

- Uygulama adresi: `http://localhost:8080`
- Sağlık kontrolü: `http://localhost:8080/health` (`"status": "healthy"`, `"database_connected": true`)
- Konteyner durumunu ve sağlık bilgisini kontrol etmek için:
  ```bash
  docker ps
  ```
- Canlı logları izlemek için:
  ```bash
  docker compose logs -f
  ```
- Durdurmak için (veriler `./data` klasöründe korunur):
  ```bash
  docker compose down
  ```

### Seçenek B: Doğrudan Docker CLI (`docker build` ve `docker run`)

1. **Docker imajını oluşturun:**
   ```bash
   docker build -t selcuk-cap-ydp-takip:final .
   ```
2. **Kalıcı veri hacmi (`volume`) ile çalıştırın (SQLite):**
   ```bash
   docker run -d --name selcuk_cap_ydp -p 8080:8080 -v selcuk_cap_data:/app/data selcuk-cap-ydp-takip:final
   ```
3. **İsteğe bağlı — PostgreSQL (`DATABASE_URL`) ile çalıştırma:**
   ```bash
   docker run -d --name selcuk_cap_ydp -p 8080:8080 -e DATABASE_URL="postgresql://KULLANICI:SIFRE@SUNUCU/VERITABANI?sslmode=require" selcuk-cap-ydp-takip:final
   ```
4. **Konteyneri durdurma ve kaldırma:**
   ```bash
   docker stop selcuk_cap_ydp && docker rm selcuk_cap_ydp
   ```

### Temiz Ortam Kurulum ve Çalışma Testi Adımları

Projenin sıfırdan temiz bir ortamda hatasız kurulduğunu ve çalıştığını doğrulamak için aşağıdaki adımlar izlenir:

1. **Önbelleksiz temiz imaj derlemesi:**
   ```bash
   docker build --no-cache -t selcuk-cap-ydp-takip:final .
   ```
2. **Sıfır veri ile başlatma ve sağlık doğrulaması:**
   ```bash
   docker run -d --name selcuk_clean_test -p 8080:8080 -v selcuk_clean_data:/app/data selcuk-cap-ydp-takip:final
   ```
   Tarayıcıdan veya terminalden `http://localhost:8080/health` adresine gidildiğinde `{"status": "healthy", "database": "sqlite", "database_connected": true, ...}` yanıtı alınır ve ilk açılışta veritabanı şeması, 135 AKTS ÇAP protokolü, v1 yönerge kuralları ve örnek test verileri otomatik oluşturulur.
3. **Otomatik fonksiyonel ve güvenlik test paketini temiz konteyner içinde çalıştırma:**
   - **Windows PowerShell:**
     ```powershell
     docker run --rm -v "${PWD}/tests:/app/tests:ro" selcuk-cap-ydp-takip:final python -m unittest discover -s tests -v
     ```
   - **Linux / macOS:**
     ```bash
     docker run --rm -v "$(pwd)/tests:/app/tests:ro" selcuk-cap-ydp-takip:final python -m unittest discover -s tests -v
     ```
   Beklenen çıktı: `Ran 6 tests ... OK` (tüm fonksiyonel akışlar ve `SEC-01..SEC-14` güvenlik kontrolleri).
4. **Veri kalıcılığı doğrulaması ve temizlik:**
   ```bash
   docker restart selcuk_clean_test
   docker rm -f selcuk_clean_test
   docker volume rm selcuk_clean_data
   ```
5. **Sunum günü için çevrimdışı imaj yedeği (isteğe bağlı):**
   ```bash
   docker save -o selcuk-cap-ydp-takip.tar selcuk-cap-ydp-takip:final
   # Başka bir makinede yüklemek için:
   docker load -i selcuk-cap-ydp-takip.tar
   ```

---

## 3. Yerel Python ile Kurulum ve Çalıştırma (Docker Olmadan)

### Gereksinimler
- **Python 3.12 veya üzeri** (yerel SQLite çalıştırması için ek paket kurulumu gerekmez).
- Canlı ortamda PostgreSQL kullanılacaksa: `pip install -r requirements.txt` (`psycopg[binary]`).

### Adımlar
1. Bu klasörde bir terminal açın (veya Windows'ta `BASLAT.bat` dosyasına çift tıklayın):
   ```bash
   python server.py
   ```
2. Tarayıcıda açın:
   ```text
   http://localhost:8080
   ```
3. İlk açılışta `data/cap_ydp.sqlite3` veritabanı otomatik oluşturulur; resmi müfredat, EE→BM ÇAP Protokolü (135 AKTS), YDP havuzu, v1 yönerge kuralları ve örnek test verileri yüklenir.

> HTML dosyalarını doğrudan dosya sisteminden veya Live Server ile açmayın; oturum, güvenlik başlıkları ve veritabanı için `server.py` (veya Docker konteyneri) üzerinden çalıştırılmalıdır.

---

## 4. Test Hesapları (Güçlü ve Ortak Olmayan Şifreler)

Tüm not, belge ve kayıtlar test amaçlı kurgusal örneklerdir. Şifreler veritabanında düz metin saklanmaz; `PBKDF2-HMAC-SHA256` (200.000 iterasyon + rastgele tuz) ile özetlenir.

| Rol | Kullanıcı Adı | Şifre | Açıklama |
| --- | --- | --- | --- |
| **Koordinatör** | `koordinator` | `Slk!Koord#2026` | Doç. Dr. İlker Ali ÖZKAN |
| **Bölüm Başkanı** | `baskan` | `Slk!Baskan#2026` | Prof. Dr. Fatih BAŞÇİFTÇİ (Salt-Okunur) |
| **ÇAP Öğrencisi** | `2022331001` | `Slk!Cap2022#91` | Karima Zoubir (EE → BM ÇAP, 135 AKTS protokolü) |
| **YDP Öğrencisi** | `2022332002` | `Slk!Ydp2022#84` | Rim Allaf (Mekatronik → BM YDP, sertifika adayı) |
| **YDP Öğrencisi** | `2023332003` | `Slk!Ydp2023#73` | Zeynep Karaca (Makine → BM YDP, GANO < 2.30 uyarı örneği) |

---

## 5. Otomatik Fonksiyonel ve Güvenlik Testleri

Kendi yerel test ortamınızda (veya yukarıdaki Docker komutuyla) tüm fonksiyonel akışları ve `SEC-01..SEC-14` sızma testi kontrollerini çalıştırmak için:

```bash
python -m unittest discover -s tests -v
```

Test paketi (`tests/test_suite.py` — 6 kapsamlı test grubu) şunları doğrular:
- Sağlık kontrolü (`/health`), halka açık mevzuat erişimi, kaynak/DB sızıntı engeli (`SEC-09`)
- Sunucu tarafı RBAC, yetkisiz sayfa erişiminde kurumsal `403 Erişim Yok` yanıtı, öğrenci IDOR engeli, Bölüm Başkanı salt-okunur koruması, `DELETE` ve `PUT`/`OPTIONS` engeli (`405`)
- CSRF koruması (`403`) ve 5 hatalı girişte hesap kilidi (`429`)
- Sahte PDF (magic-byte) ve zararlı `/JavaScript` içeren PDF yükleme engeli, belge sürümleme (v1 → v2), belge kilidi (`409`) ve belge indirme / `doc_group_id` / `request_id` IDOR engeli
- Dönem sonu transkript zorunluluğu, `resubmit` transkript sahiplik/tür kontrolü (`SEC-11`), program türüne aykırı/çift karar engeli (`SEC-13`), güçlü şifre ve GANO sınır doğrulaması (`SEC-14`)
- Sürümlü yönerge güncellemesinde geçmiş kontrol kayıtlarının bozulmaması ve dondurulmuş öğrenci kural istisnası

---

## 6. Render + Neon PostgreSQL ile Canlıya Alma

1. **Neon** üzerinde ücretsiz bir PostgreSQL veritabanı oluşturun ve SSL etkin bağlantı dizesini (`DATABASE_URL`) kopyalayın. (Kaynak koda veya e-postaya yazmayın.)
2. Bu klasörün içeriğini bir GitHub deposunun köküne yükleyin.
3. **Render → New → Web Service** üzerinden GitHub deponuzu bağlayın (`render.yaml` otomatik algılanır):
   - Runtime: `Docker`
   - Instance Type: `Free`
   - Health Check Path: `/health`
   - Environment Variable: `DATABASE_URL` = Neon bağlantı dizesi
4. `RENDER` ortamında `DATABASE_URL` tanımlı değilse uygulama veri kaybını önlemek için başlamayı reddeder.
5. Dağıtım sonrası `/health` adresinde `"database": "postgresql"` ve `"database_connected": true` çıktısını doğrulayın.

---

## 7. Resmi Yönerge / Rehber İnceleme Notu (Çelişki Tespiti)

Resmi PDF belgeleri birebir incelenmiş ve aşağıdaki noktalar not edilmiştir (güncel yönergeler esas alınmıştır):
1. **ÇAP Yönergesi Madde Numaralandırması:** Şubat 2025 tarihli *Çift Anadal Rehberi* eski madde numaralarına (`Madde 8 (d)` ve `(ı)`) atıf yapmaktadır; ancak **20.05.2026 tarihli (2026-20 Senato kararlı, 02.06.2026-E.1264957)** güncel *Selçuk Üniversitesi Çift Ana Dal Yönergesi*'nde bu hükümler **Madde 9-(1)/d** (iki dönem üst üste ders almama) ve **Madde 9-(1)/e** (bir defaya mahsus 2.50 altına düşme, ikinci kez 2.72 altında kayıt silinmesi) olarak yer almaktadır.
2. **YÖK Yönetmeliği vs. Selçuk ÇAP Yönergesi İfadesi:** YÖK Yönetmeliği m.17/(4) *"bir defaya mahsus 100 üzerinden 65'e kadar düşebilir"* derken, Selçuk Üniversitesi ÇAP Yönergesi m.9-(1)/e *"bir defaya mahsus 2.50'nin altına düşebilir"* ifadesini kullanmaktadır. Sistem her iki eşiği de koordinatör ayarlarından sürümlenebilir parametre olarak tutmaktadır.
3. **ÇAP Protokolü AKTS Toplamı:** Elektrik-Elektronik → Bilgisayar Mühendisliği resmi ÇAP Protokolü 20 zorunlu ders + 8 teknik seçmeli yuva (8 dipnot muafiyeti) olmak üzere toplam **135 AKTS**'tir ve sisteme birebir aktarılmıştır.

---

## 8. Ek Dokümanlar

- [TASARIM_VE_GUVENLIK.md](TASARIM_VE_GUVENLIK.md) — Sistem mimarisi, 14 tabloluk ilişkisel veri modeli, güvenlik önlemleri ve sızma testi raporu.
- [SUNUM_REHBERI.md](SUNUM_REHBERI.md) — Komisyon sunumu için adım adım canlı akış ve olası soru-cevap rehberi.
