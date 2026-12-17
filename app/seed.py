"""İlk kurulum verileri: Resmi müfredat, EE->BM ÇAP protokolü (135 AKTS), YDP havuzu, v1 yönerge kuralları ve örnek test kayıtları."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.rules import evaluate_rules_for_student
from app.security import hash_password, now_tr_str, write_audit_log

# Güçlü ve ortak olmayan test hesapları (düz metin saklanmaz, yalnızca PBKDF2 özeti yazılır)
TEST_ACCOUNTS = [
    ("koordinator", "Slk!Koord#2026", "coordinator", "Doç. Dr. İlker Ali ÖZKAN", "koordinator@selcuk.edu.tr", None),
    ("baskan", "Slk!Baskan#2026", "chair", "Prof. Dr. Fatih BAŞÇİFTÇİ", "baskan@selcuk.edu.tr", None),
    ("2022331001", "Slk!Cap2022#91", "student", "Karima Zoubir", "2022331001@ogr.selcuk.edu.tr", "2022331001"),
    ("2022332002", "Slk!Ydp2022#84", "student", "Rim Allaf", "2022332002@ogr.selcuk.edu.tr", "2022332002"),
    ("2023332003", "Slk!Ydp2023#73", "student", "Zeynep Karaca", "2023332003@ogr.selcuk.edu.tr", "2023332003"),
]

# Bilgisayar Mühendisliği Resmi Ders Kataloğu (Senato 24.07.2026 / 2026-37)
CATALOG_COURSES = [
    # 1. Yarıyıl
    ("3301151", "MATEMATİK-1", 1, "Zorunlu", 4, 0, 4.0, 6),
    ("3301152", "FİZİK-1", 1, "Zorunlu", 3, 1, 3.5, 6),
    ("3301153", "TÜRK DİLİ-1", 1, "Zorunlu", 2, 0, 2.0, 2),
    ("3301154", "ATATÜRK İLK. VE İNKILAP TARİHİ-1", 1, "Zorunlu", 2, 0, 2.0, 2),
    ("3301155", "YABANCI DİL-1", 1, "Zorunlu", 2, 0, 2.0, 2),
    ("3301156", "BİLGİSAYAR MÜHENDİSLİĞİNE GİRİŞ", 1, "Zorunlu", 3, 0, 3.0, 4),
    ("3301157", "İŞ SAĞLIĞI VE GÜVENLİĞİ-1", 1, "Zorunlu", 2, 0, 2.0, 2),
    ("3301158", "LİNEER CEBİR", 1, "Zorunlu", 3, 0, 3.0, 6),
    # 2. Yarıyıl
    ("3301251", "MATEMATİK-2", 2, "Zorunlu", 4, 0, 4.0, 6),
    ("3301252", "FİZİK-2", 2, "Zorunlu", 3, 1, 3.5, 6),
    ("3301253", "TÜRK DİLİ-2", 2, "Zorunlu", 2, 0, 2.0, 2),
    ("3301254", "ATATÜRK İLK. VE İNKILAP TARİHİ-2", 2, "Zorunlu", 2, 0, 2.0, 2),
    ("3301255", "YABANCI DİL-2", 2, "Zorunlu", 2, 0, 2.0, 2),
    ("3301256", "PROGRAMLAMA DİLİ-1", 2, "Zorunlu", 3, 1, 3.5, 4),
    ("3301257", "İŞ SAĞLIĞI VE GÜVENLİĞİ-2", 2, "Zorunlu", 2, 0, 2.0, 2),
    ("3301258", "AYRIK MATEMATİK", 2, "Zorunlu", 3, 0, 3.0, 6),
    # 3. Yarıyıl
    ("3301351", "NESNEYE YÖNELİK PROGRAMLAMA DİLİ", 3, "Zorunlu", 3, 1, 3.5, 4),
    ("3301352", "İŞLETİM SİSTEMLERİ", 3, "Zorunlu", 3, 1, 3.5, 4),
    ("3301353", "MANTIK DEVRELERİ-1", 3, "Zorunlu", 3, 1, 3.5, 4),
    ("3301354", "VERİ YAPILARI VE UYGULAMALARI", 3, "Zorunlu", 3, 1, 3.5, 4),
    ("3301355", "ELEKTRONİK DEVRE ELEMANLARI VE ÖLÇME", 3, "Zorunlu", 3, 1, 3.5, 4),
    ("3301356", "SAYISAL YÖNTEMLER", 3, "Zorunlu", 3, 0, 3.0, 5),
    ("3301357", "İSTATİSTİK VE OLASILIK", 3, "Zorunlu", 3, 0, 3.0, 5),
    # 4. Yarıyıl
    ("3301451", "MÜHENDİSLİK MATEMATİĞİ", 4, "Zorunlu", 3, 0, 3.0, 7),
    ("3301452", "PROGRAMLAMA DİLİ-2", 4, "Zorunlu", 3, 1, 3.5, 4),
    ("3301453", "MANTIK DEVRELERİ-2", 4, "Zorunlu", 3, 1, 3.5, 4),
    ("3301454", "VERİ TABANI YÖNETİM SİSTEMLERİ", 4, "Zorunlu", 3, 1, 3.5, 5),
    ("3301455", "YAZILIM MÜHENDİSLİĞİ", 4, "Zorunlu", 3, 1, 3.5, 4),
    ("3301456", "MOBİL PROGRAMLAMA", 4, "Zorunlu", 3, 1, 3.5, 4),
    # 5. Yarıyıl Zorunlu + Teknik Seçmeli
    ("3301551", "MİKROİŞLEMCİLER VE MİKRODENETLEYİCİLER", 5, "Zorunlu", 3, 1, 3.5, 5),
    ("3301552", "PROGRAMLAMA DİLİ-3", 5, "Zorunlu", 3, 1, 3.5, 5),
    ("3301553", "VERİ HABERLEŞMESİ VE AĞLAR", 5, "Zorunlu", 3, 1, 3.5, 5),
    ("3301554", "TEKNİK İNGİLİZCE", 5, "Zorunlu", 3, 0, 3.0, 3),
    ("3301561", "SİNYAL İŞLEME", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301562", "TASARIM DESENLERİ", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301563", "İNSAN BİLGİSAYAR ETKİLEŞİMİ", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301567", "WEB TASARIMI", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301568", "VERİ MADENCİLİĞİ", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301570", "VERİ TABANI PROGRAMLAMA", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301571", "MAKİNE ÖĞRENMESİ", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301572", "ALGORİTMA ANALİZİ", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301574", "NESNELERİN İNTERNETİ", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301577", "SİBER SİSTEMLER VE BİLGİ GÜVENLİĞİ", 5, "Teknik Seçmeli", 3, 0, 3.0, 4),
    # 6. Yarıyıl Zorunlu + Teknik Seçmeli
    ("3301651", "YAPAY ZEKA", 6, "Zorunlu", 3, 1, 3.5, 4),
    ("3301652", "OTOMATA TEORİSİ VE BİÇİMSEL DİLLER", 6, "Zorunlu", 3, 1, 3.5, 4),
    ("3301653", "GÖRÜNTÜ İŞLEME", 6, "Zorunlu", 3, 1, 3.5, 4),
    ("3301654", "MÜHENDİSLİK TASARIMI", 6, "Zorunlu", 0, 2, 1.0, 6),
    ("3301661", "SİSTEM PROGRAMLAMA", 6, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301662", "BİLGİSAYAR VE AĞ GÜVENLİĞİ", 6, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301663", "GÖMÜLÜ SİSTEMLER", 6, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301665", "ROBOTİK", 6, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301667", "WEB SERVİSLERİ", 6, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301670", "KRİPTOLOJİ", 6, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301674", "WEB PROGRAMLAMA", 6, "Teknik Seçmeli", 3, 0, 3.0, 4),
    # 7. Yarıyıl Zorunlu + Teknik Seçmeli
    ("3301751", "BİLGİSAYAR MÜHENDİSLİĞİ UYGULAMALARI", 7, "Zorunlu", 0, 2, 1.0, 4),
    ("3301752", "BİLGİSAYAR MİMARİSİ VE ORGANİZASYONU", 7, "Zorunlu", 3, 1, 3.5, 4),
    ("3301753", "VERİ BİLİMİ", 7, "Zorunlu", 3, 0, 3.0, 4),
    ("3301754", "GİRİŞİMCİLİK UYGULAMALARI", 7, "Zorunlu", 2, 1, 2.5, 4),
    ("3301767", "BULUT BİLİŞİM", 7, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301770", "VERİ İLETİŞİM TEKNİKLERİ", 7, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301771", "OYUN PROGRAMLAMA", 7, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301774", "MVC TABANLI WEB MİMARİSİ", 7, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301777", "BLOKZİNCİR TEMELLERİ", 7, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301778", "BÜYÜK VERİ ANALİTİĞİ", 7, "Teknik Seçmeli", 3, 0, 3.0, 4),
    ("3301779", "BİLGİSAYARLA GÖRME", 7, "Teknik Seçmeli", 3, 0, 3.0, 4),
    # 8. Yarıyıl
    ("3301851", "İŞLETMEDE MESLEKİ EĞİTİM", 8, "Zorunlu", 5, 15, 12.5, 20),
    ("3301852", "STAJ 1", 8, "Zorunlu", 0, 2, 1.0, 5),
    ("3301853", "STAJ 2", 8, "Zorunlu", 0, 2, 1.0, 5),
]

# Resmi Elektrik-Elektronik Müh. -> Bilgisayar Müh. ÇAP Protokolü (28 satır, 8 seçmeli yuva, 8 dipnot, toplam 135 AKTS)
OFFICIAL_CAP_PROTOCOL_EE_BM = [
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301156", "3301156", "BİLGİSAYAR MÜHENDİSLİĞİNE GİRİŞ", 1, 4, 0, None, None, None, None, None, 1),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301351", "3301351", "NESNEYE YÖNELİK PROG. DİLİ", 3, 4, 0, None, None, None, None, None, 2),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301352", "3301352", "İŞLETİM SİSTEMLERİ", 3, 4, 0, None, None, None, None, None, 3),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301354", "3301354", "VERİ YAPILARI VE UYGULAMALARI", 3, 4, 0, 1, "3302458", "Veri Yapıları (4. Yarıyıl T.S.)", "3301354", "Dipnot 1: EE 3302458 Veri Yapıları dersi alınırsa 3301354 dersinden muaf sayılır.", 4),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301452", "3301452", "PROGRAMLAMA DİLİ-2", 4, 4, 0, None, None, None, None, None, 5),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301454", "3301454", "VERİ TABANI YÖNETİM SİSTEMLERİ", 4, 5, 0, None, None, None, None, None, 6),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301455", "3301455", "YAZILIM MÜHENDİSLİĞİ", 4, 4, 0, None, None, None, None, None, 7),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301456", "3301456", "MOBİL PROGRAMLAMA", 4, 4, 0, None, None, None, None, None, 8),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301552", "3301552", "PROGRAMLAMA DİLİ-3", 5, 5, 0, None, None, None, None, None, 9),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301553", "3301553", "VERİ HABERLEŞMESİ VE AĞLAR", 5, 5, 0, None, None, None, None, None, 10),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "SLOT-5-TS1", None, "5. YARIYIL TEKNİK SEÇMELİ DERS (YUVA 1)", 5, 4, 1, 2, "3302758", "Sayısal Sinyal İşleme (7. Yarıyıl T.S.)", "3301561", "Dipnot 2: EE 3302758 Sayısal Sinyal İşleme alınırsa 3301561 Sinyal İşleme dersinden muaf sayılır.", 11),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "SLOT-5-TS2", None, "5. YARIYIL TEKNİK SEÇMELİ DERS (YUVA 2)", 5, 4, 1, 3, "3302459", "Mühendislik Veri Madenciliği (4. Yarıyıl T.S.)", "3301568", "Dipnot 3: EE 3302459 Mühendislik Veri Madenciliği alınırsa 3301568 Veri Madenciliği dersinden muaf sayılır.", 12),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "SLOT-5-TS3", None, "5. YARIYIL TEKNİK SEÇMELİ DERS (YUVA 3)", 5, 4, 1, None, None, None, None, "5. yarıyıl teknik seçmeli havuzundan seçilir.", 13),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301651", "3301651", "YAPAY ZEKA", 6, 4, 0, 4, "3302561", "Makine Öğrenmesi ve Yapay Zekâ (5. Yarıyıl T.S.)", "3301651", "Dipnot 4: EE 3302561 Makine Öğrenmesi ve Yapay Zekâ alınırsa 3301651 Yapay Zeka dersinden muaf sayılır.", 14),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301652", "3301652", "OTOMATA TEORİSİ VE BİÇİMSEL DİLLER", 6, 4, 0, None, None, None, None, None, 15),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301653", "3301653", "GÖRÜNTÜ İŞLEME", 6, 4, 0, 5, "3302659", "Görüntü İşleme (6. Yarıyıl T.S.)", "3301653", "Dipnot 5: EE 3302659 Görüntü İşleme alınırsa 3301653 Görüntü İşleme dersinden muaf sayılır.", 16),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301654", "3301654", "MÜHENDİSLİK TASARIMI", 6, 6, 0, None, None, None, None, None, 17),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "SLOT-6-TS1", None, "6. YARIYIL TEKNİK SEÇMELİ DERS (YUVA 1)", 6, 4, 1, 6, "3302656", "Gömülü Sistemler (6. Yarıyıl T.S.)", "3301663", "Dipnot 6: EE 3302656 Gömülü Sistemler alınırsa 3301663 Gömülü Sistemler dersinden muaf sayılır.", 18),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "SLOT-6-TS2", None, "6. YARIYIL TEKNİK SEÇMELİ DERS (YUVA 2)", 6, 4, 1, 7, "3302563", "Robotik Sistemlere Giriş (5. Yarıyıl T.S.)", "3301665", "Dipnot 7: EE 3302563 Robotik Sistemlere Giriş alınırsa 3301665 Robotik dersinden muaf sayılır.", 19),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "SLOT-6-TS3", None, "6. YARIYIL TEKNİK SEÇMELİ DERS (YUVA 3)", 6, 4, 1, None, None, None, None, "6. yarıyıl teknik seçmeli havuzundan seçilir.", 20),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301751", "3301751", "BİLGİSAYAR MÜHENDİSLİĞİ UYGULAMALARI", 7, 4, 0, None, None, None, None, None, 21),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301752", "3301752", "BİLGİSAYAR MİMARİSİ VE ORGANİZASYONU", 7, 4, 0, None, None, None, None, None, 22),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301753", "3301753", "VERİ BİLİMİ", 7, 4, 0, None, None, None, None, None, 23),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "SLOT-7-TS1", None, "7. YARIYIL TEKNİK SEÇMELİ DERS (YUVA 1)", 7, 4, 1, 8, "3302556", "Veri İletişim Teknikleri (5. Yarıyıl T.S.)", "3301770", "Dipnot 8: EE 3302556 Veri İletişim Teknikleri alınırsa 3301770 Veri İletişim Teknikleri dersinden muaf sayılır.", 24),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "SLOT-7-TS2", None, "7. YARIYIL TEKNİK SEÇMELİ DERS (YUVA 2)", 7, 4, 1, None, None, None, None, "7. yarıyıl teknik seçmeli havuzundan seçilir.", 25),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301851", "3301851", "İŞLETMEDE MESLEKİ EĞİTİM", 8, 20, 0, None, None, None, None, None, 26),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301852", "3301852", "STAJ 1", 8, 5, 0, None, None, None, None, None, 27),
    ("CAP-EE-BM", "Elektrik-Elektronik Mühendisliği", "Bilgisayar Mühendisliği", "CAP", "3301853", "3301853", "STAJ 2", 8, 5, 0, None, None, None, None, None, 28),
]

# Bilgisayar Mühendisliği Yandal (YDP) İlan Edilen Ders Havuzu (>= 60 AKTS, öğrenci en az 30 AKTS ve 6 ders seçer - Madde 5-(1)/g)
OFFICIAL_YDP_POOL_BM = [
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301156", "3301156", "BİLGİSAYAR MÜHENDİSLİĞİNE GİRİŞ", 1, 4, 0, None, None, None, None, "Yandal temel ders havuzu", 1),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301256", "3301256", "PROGRAMLAMA DİLİ-1", 2, 4, 0, None, None, None, None, "Yandal temel ders havuzu", 2),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301351", "3301351", "NESNEYE YÖNELİK PROGRAMLAMA DİLİ", 3, 4, 0, None, None, None, None, "Yandal temel ders havuzu", 3),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301354", "3301354", "VERİ YAPILARI VE UYGULAMALARI", 3, 4, 0, None, None, None, None, "Yandal temel ders havuzu", 4),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301452", "3301452", "PROGRAMLAMA DİLİ-2", 4, 4, 0, None, None, None, None, "Yandal temel ders havuzu", 5),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301454", "3301454", "VERİ TABANI YÖNETİM SİSTEMLERİ", 4, 5, 0, None, None, None, None, "Yandal temel ders havuzu", 6),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301455", "3301455", "YAZILIM MÜHENDİSLİĞİ", 4, 4, 0, None, None, None, None, "Yandal temel ders havuzu", 7),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301456", "3301456", "MOBİL PROGRAMLAMA", 4, 4, 0, None, None, None, None, "Yandal temel ders havuzu", 8),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301552", "3301552", "PROGRAMLAMA DİLİ-3", 5, 5, 0, None, None, None, None, "Yandal ileri ders havuzu", 9),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301553", "3301553", "VERİ HABERLEŞMESİ VE AĞLAR", 5, 5, 0, None, None, None, None, "Yandal ileri ders havuzu", 10),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301651", "3301651", "YAPAY ZEKA", 6, 4, 0, None, None, None, None, "Yandal ileri ders havuzu", 11),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301653", "3301653", "GÖRÜNTÜ İŞLEME", 6, 4, 0, None, None, None, None, "Yandal ileri ders havuzu", 12),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-3301753", "3301753", "VERİ BİLİMİ", 7, 4, 0, None, None, None, None, "Yandal ileri ders havuzu", 13),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-SLOT-TS1", None, "TEKNİK SEÇMELİ YUVA 1 (YANDAL)", 6, 4, 1, None, None, None, None, "Bölüm teknik seçmeli havuzundan koordinatör onayıyla seçilir.", 14),
    ("YDP-BM", "Fakülte İçi Mühendislik", "Bilgisayar Mühendisliği", "YDP", "YDP-SLOT-TS2", None, "TEKNİK SEÇMELİ YUVA 2 (YANDAL)", 7, 4, 1, None, None, None, None, "Bölüm teknik seçmeli havuzundan koordinatör onayıyla seçilir.", 15),
]


def _make_minimal_pdf(title_ascii: str, subtitle_ascii: str) -> bytes:
    """Güvenlik denetiminden geçen geçerli, temiz örnek PDF belgesi üretir."""
    stream_text = (
        f"BT /F1 14 Tf 50 750 Td ({title_ascii}) Tj "
        f"0 -24 Td /F1 11 Tf ({subtitle_ascii}) Tj ET"
    ).encode("ascii")
    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_text)} >> stream\n".encode("ascii")
        + stream_text
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def seed_if_empty(db: Any) -> None:
    """Veritabanı boşsa resmi müfredat, yönerge v1 ve sentetik örnek kayıtları yükler."""
    if db.fetchone("SELECT 1 AS ok FROM users LIMIT 1"):
        return

    ts = now_tr_str()
    system_actor = {"username": "sistem", "full_name": "Sistem Kurulumu", "role": "system"}

    # 1. Kullanıcı hesapları
    for username, raw_pass, role, full_name, email, student_id in TEST_ACCOUNTS:
        db.execute(
            """
            INSERT INTO users (username, password_hash, role, full_name, email, student_id, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (username, hash_password(raw_pass), role, full_name, email, student_id, ts),
        )

    # 2. Müfredat sürümü & Ders kataloğu
    curr_id = db.insert_returning_id(
        """
        INSERT INTO curriculum_versions (department, version_label, senate_ref, notes, is_active, created_by, created_at)
        VALUES (?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "Bilgisayar Mühendisliği",
            "Bilgisayar Mühendisliği — 24.07.2026 Müfredatı",
            "Senato 24.07.2026 / 2026-37",
            "Teknoloji Fakültesi Bilgisayar Mühendisliği güncel lisans ders kataloğu.",
            "Doç. Dr. İlker Ali ÖZKAN",
            ts,
        ),
    )

    for code, name, sem, ctype, theory, lab, credit, ects in CATALOG_COURSES:
        db.execute(
            """
            INSERT INTO catalog_courses (
                curriculum_version_id, code, name, semester, course_type,
                theory, lab, credit, ects, is_active, updated_by, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (curr_id, code, name, sem, ctype, theory, lab, credit, ects, "Doç. Dr. İlker Ali ÖZKAN", ts),
        )

    # 3. Resmi Protokol ve YDP Havuzu
    for row in OFFICIAL_CAP_PROTOCOL_EE_BM + OFFICIAL_YDP_POOL_BM:
        db.execute(
            """
            INSERT INTO protocol_items (
                protocol_code, source_dept, target_dept, program_type, slot_code,
                course_code, title, semester, ects, is_elective_slot, footnote_no,
                exemption_source_code, exemption_source_name, exemption_target_code,
                exemption_note, sort_order
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            row,
        )

    # 4. Sürümlü Resmi Yönerge Kuralları (v1 - birebir yönerge metinleriyle uyumlu)
    cap_rules_v1 = {
        "grad_min_major_gano": 2.72,
        "single_drop_major_gano": 2.50,
        "second_drop_major_gano": 2.72,
        "max_consecutive_no_course_terms": 2,
        "max_study_years": 7,
        "protocol_total_ects": 135,
        "require_major_graduation": True,
    }
    ydp_rules_v1 = {
        "min_major_gano": 2.30,
        "min_minor_gano": 2.00,
        "max_consecutive_low_minor_gano_terms": 2,
        "max_consecutive_no_course_terms": 2,
        "min_ects": 30,
        "min_courses": 6,
        "extra_semesters_after_major": 2,
        "require_major_graduation": True,
    }

    cap_rv_id = db.insert_returning_id(
        """
        INSERT INTO rule_versions (
            program_type, version_no, title, effective_date, senate_ref,
            article_ref, rules_json, change_reason, is_active, created_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "CAP",
            1,
            "Çift Anadal Yönergesi (Resmi Yürürlük Sürümü)",
            "20.05.2026",
            "Senato 20.05.2026 / 2026-20 (Evrak: 02.06.2026-E.1264957)",
            "Madde 7-(2), Madde 8-(1)/c-ç-d, Madde 9-(1)/d-e",
            json.dumps(cap_rules_v1, ensure_ascii=False),
            "Selçuk Üniversitesi Çift Ana Dal Yönergesi ilk kurulum sürümü.",
            "Doç. Dr. İlker Ali ÖZKAN",
            ts,
        ),
    )

    ydp_rv_id = db.insert_returning_id(
        """
        INSERT INTO rule_versions (
            program_type, version_no, title, effective_date, senate_ref,
            article_ref, rules_json, change_reason, is_active, created_by, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (
            "YDP",
            1,
            "Yan Dal Yönergesi (Resmi Yürürlük Sürümü)",
            "26.10.2023",
            "Senato 26.10.2023 / 2023-131",
            "Madde 5-(1)/g, Madde 7-(4)-(5)-(6)-(8)-(9)",
            json.dumps(ydp_rules_v1, ensure_ascii=False),
            "Selçuk Üniversitesi Yan Dal Yönergesi ilk kurulum sürümü.",
            "Doç. Dr. İlker Ali ÖZKAN",
            ts,
        ),
    )

    # 5. Kabul Edilmiş Örnek Öğrenciler (tamamen kurgusal/sentetik veriler)
    students_seed = [
        (
            "2022331001", "Karima Zoubir", "2022331001@ogr.selcuk.edu.tr", "0555 101 20 30",
            "CAP", "Teknoloji Fakültesi", "Elektrik-Elektronik Mühendisliği",
            "Teknoloji Fakültesi", "Bilgisayar Mühendisliği", "CAP-EE-BM",
            curr_id, "2024-2025 Güz", 3.34, 0, 0, 0, 0, "AKTIF",
            "EE->BM 135 AKTS ÇAP protokolü kapsamında aktif öğrenci. Dipnot 1 muafiyeti onaylı.",
        ),
        (
            "2022332002", "Rim Allaf", "2022332002@ogr.selcuk.edu.tr", "0555 202 30 40",
            "YDP", "Teknoloji Fakültesi", "Mekatronik Mühendisliği",
            "Teknoloji Fakültesi", "Bilgisayar Mühendisliği", "YDP-BM",
            curr_id, "2024-2025 Güz", 3.18, 0, 0, 0, 1, "AKTIF",
            "Anadal mezuniyeti tamamlandı; 30 AKTS ve 6 ders şartını tamamlayarak Yan Dal Sertifikasına aday.",
        ),
        (
            "2023332003", "Zeynep Karaca", "2023332003@ogr.selcuk.edu.tr", "0555 303 40 50",
            "YDP", "Teknoloji Fakültesi", "Makine Mühendisliği",
            "Teknoloji Fakültesi", "Bilgisayar Mühendisliği", "YDP-BM",
            curr_id, "2025-2026 Güz", 2.18, 1, 0, 0, 0, "AKTIF",
            "Anadal GANO 2.30 eşiğinin altında (Madde 7-(5) uyarı örneği).",
        ),
    ]

    for st in students_seed:
        db.execute(
            """
            INSERT INTO students (
                student_id, full_name, email, phone, program_type,
                major_faculty, major_dept, target_faculty, target_dept,
                protocol_code, curriculum_version_id, admission_term,
                major_gano, major_gano_drop_count, consecutive_no_course_terms,
                consecutive_low_minor_gano_terms, major_graduated, status, notes,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*st, ts, ts),
        )

    # 6. Örnek Belgeler (sürümlemeli, gerçek geçerli PDF baytlarıyla)
    pdf_ayse_tr = _make_minimal_pdf("SELCUK UNIVERSITESI - TRANSKRIPT (ORNEK)", "Ogrenci: 2022331001 - 2025-2026 Bahar")
    pdf_ayse_proto = _make_minimal_pdf("SELCUK UNIVERSITESI - CAP PROTOKOL FORMU", "Ogrenci: 2022331001 - EE -> BM")
    pdf_kerem_tr = _make_minimal_pdf("SELCUK UNIVERSITESI - YANDAL TRANSKRIPT", "Ogrenci: 2022332002 - 2025-2026 Bahar")

    doc_ayse_tr_id = db.insert_returning_id(
        """
        INSERT INTO documents (
            doc_group_id, version_no, is_latest, student_id, doc_type, term,
            original_name, stored_name, mime_type, size_bytes, sha256, content,
            status, review_note, request_id, uploaded_by, reviewed_by, reviewed_at, created_at
        ) VALUES (?, 1, 1, ?, ?, ?, ?, ?, 'application/pdf', ?, ?, ?, 'ONAYLI_KILITLI', ?, NULL, ?, ?, ?, ?)
        """,
        (
            "GRP-2022331001-TR-2025B",
            "2022331001",
            "DONEM_SONU_TRANSKRIPT",
            "2025-2026 Bahar",
            "2022331001_2025_2026_bahar_transkript.pdf",
            "seed_2022331001_tr_v1.pdf",
            len(pdf_ayse_tr),
            hashlib.sha256(pdf_ayse_tr).hexdigest(),
            pdf_ayse_tr,
            "Dönem sonu notları ile resmi transkript eşleşti ve onaylandı.",
            "2022331001",
            "Doç. Dr. İlker Ali ÖZKAN",
            ts,
            ts,
        ),
    )

    db.execute(
        """
        INSERT INTO documents (
            doc_group_id, version_no, is_latest, student_id, doc_type, term,
            original_name, stored_name, mime_type, size_bytes, sha256, content,
            status, review_note, request_id, uploaded_by, reviewed_by, reviewed_at, created_at
        ) VALUES (?, 1, 1, ?, ?, ?, ?, ?, 'application/pdf', ?, ?, ?, 'ONAYLI_KILITLI', ?, NULL, ?, ?, ?, ?)
        """,
        (
            "GRP-2022331001-PROTO",
            "2022331001",
            "PROTOKOL_FORMU",
            "2024-2025 Güz",
            "2022331001_cap_kabul_protokol_imzali.pdf",
            "seed_2022331001_proto_v1.pdf",
            len(pdf_ayse_proto),
            hashlib.sha256(pdf_ayse_proto).hexdigest(),
            pdf_ayse_proto,
            "4 nüsha ıslak imzalı protokol arşivlendi.",
            "2022331001",
            "Doç. Dr. İlker Ali ÖZKAN",
            ts,
            ts,
        ),
    )

    doc_kerem_tr_id = db.insert_returning_id(
        """
        INSERT INTO documents (
            doc_group_id, version_no, is_latest, student_id, doc_type, term,
            original_name, stored_name, mime_type, size_bytes, sha256, content,
            status, review_note, request_id, uploaded_by, reviewed_by, reviewed_at, created_at
        ) VALUES (?, 1, 1, ?, ?, ?, ?, ?, 'application/pdf', ?, ?, ?, 'ONAYLI_KILITLI', ?, NULL, ?, ?, ?, ?)
        """,
        (
            "GRP-2022332002-TR-2025B",
            "2022332002",
            "DONEM_SONU_TRANSKRIPT",
            "2025-2026 Bahar",
            "2022332002_2025_2026_bahar_transkript.pdf",
            "seed_2022332002_tr_v1.pdf",
            len(pdf_kerem_tr),
            hashlib.sha256(pdf_kerem_tr).hexdigest(),
            pdf_kerem_tr,
            "Yandal dönem sonu transkripti onaylandı.",
            "2022332002",
            "Doç. Dr. İlker Ali ÖZKAN",
            ts,
            ts,
        ),
    )

    # 7. Örnek Ders Denemeleri (her deneme ayrı satır; kalma + tekrar + dipnot muafiyeti + onay bekleyen dahil)
    def _proto_id(protocol_code: str, slot_code: str) -> int | None:
        r = db.fetchone(
            "SELECT id FROM protocol_items WHERE protocol_code = ? AND slot_code = ?",
            (protocol_code, slot_code),
        )
        return int(r["id"]) if r else None

    attempts_seed = [
        # Karima Zoubir (ÇAP - 2022331001): Geçen dersler, 1. alış FF + 2. alış BB tekrarı, Dipnot 1 Muafiyeti, Onay Bekleyen not
        ("2022331001", _proto_id("CAP-EE-BM", "3301156"), "3301156", "3301156", "BİLGİSAYAR MÜHENDİSLİĞİNE GİRİŞ", 4, "2024-2025 Güz", 1, "AA", 4.00, 0, None, "ONAYLI_KILITLI", doc_ayse_tr_id, "Transkript ile doğrulandı.", "2022331001", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022331001", _proto_id("CAP-EE-BM", "3301351"), "3301351", "3301351", "NESNEYE YÖNELİK PROG. DİLİ", 4, "2024-2025 Güz", 1, "BA", 3.50, 0, None, "ONAYLI_KILITLI", doc_ayse_tr_id, "Transkript ile doğrulandı.", "2022331001", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022331001", _proto_id("CAP-EE-BM", "3301352"), "3301352", "3301352", "İŞLETİM SİSTEMLERİ", 4, "2024-2025 Bahar", 1, "FF", 0.00, 0, None, "ONAYLI_KILITLI", doc_ayse_tr_id, "1. deneme başarısız (tarihçede korunur).", "2022331001", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022331001", _proto_id("CAP-EE-BM", "3301352"), "3301352", "3301352", "İŞLETİM SİSTEMLERİ", 4, "2025-2026 Güz", 2, "BB", 3.00, 0, None, "ONAYLI_KILITLI", doc_ayse_tr_id, "2. denemede başarıyla tamamlandı.", "2022331001", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022331001", _proto_id("CAP-EE-BM", "3301354"), "3301354", "3301354", "VERİ YAPILARI VE UYGULAMALARI", 4, "2024-2025 Bahar", 1, "MUAF", None, 1, 1, "ONAYLI_KILITLI", doc_ayse_tr_id, "Dipnot 1: Anadal EE 3302458 Veri Yapıları dersi ile muafiyet onaylandı.", "koordinator", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022331001", _proto_id("CAP-EE-BM", "3301452"), "3301452", "3301452", "PROGRAMLAMA DİLİ-2", 4, "2025-2026 Güz", 1, "CB", 2.50, 0, None, "ONAYLI_KILITLI", doc_ayse_tr_id, "Transkript ile doğrulandı.", "2022331001", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022331001", _proto_id("CAP-EE-BM", "3301454"), "3301454", "3301454", "VERİ TABANI YÖNETİM SİSTEMLERİ", 5, "2025-2026 Bahar", 1, "BA", 3.50, 0, None, "ONAYLI_KILITLI", doc_ayse_tr_id, "Transkript ile doğrulandı.", "2022331001", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022331001", _proto_id("CAP-EE-BM", "3301455"), "3301455", "3301455", "YAZILIM MÜHENDİSLİĞİ", 4, "2025-2026 Bahar", 1, "AA", 4.00, 0, None, "ONAYLI_KILITLI", doc_ayse_tr_id, "Transkript ile doğrulandı.", "2022331001", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022331001", _proto_id("CAP-EE-BM", "SLOT-5-TS1"), "SLOT-5-TS1", "3301571", "MAKİNE ÖĞRENMESİ", 4, "2026-2027 Güz", 1, "-", None, 0, None, "ONAY_BEKLIYOR", None, "2026-2027 Güz dönemi 5. yy teknik seçmeli yuva seçimi.", "2022331001", None, None),
        ("2022331001", _proto_id("CAP-EE-BM", "3301552"), "3301552", "3301552", "PROGRAMLAMA DİLİ-3", 5, "2025-2026 Bahar", 1, "BA", 3.50, 0, None, "ONAY_BEKLIYOR", doc_ayse_tr_id, "Dönem sonu harf notu ve transkript onaya sunuldu.", "2022331001", None, None),
        # Rim Allaf (YDP - 2022332002): 30 AKTS ve 7 ders tamamladı -> Yan Dal Sertifikası için uygun!
        ("2022332002", _proto_id("YDP-BM", "YDP-3301156"), "YDP-3301156", "3301156", "BİLGİSAYAR MÜHENDİSLİĞİNE GİRİŞ", 4, "2024-2025 Güz", 1, "AA", 4.00, 0, None, "ONAYLI_KILITLI", doc_kerem_tr_id, "Onaylandı.", "2022332002", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022332002", _proto_id("YDP-BM", "YDP-3301256"), "YDP-3301256", "3301256", "PROGRAMLAMA DİLİ-1", 4, "2024-2025 Güz", 1, "BA", 3.50, 0, None, "ONAYLI_KILITLI", doc_kerem_tr_id, "Onaylandı.", "2022332002", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022332002", _proto_id("YDP-BM", "YDP-3301351"), "YDP-3301351", "3301351", "NESNEYE YÖNELİK PROGRAMLAMA DİLİ", 4, "2024-2025 Bahar", 1, "BB", 3.00, 0, None, "ONAYLI_KILITLI", doc_kerem_tr_id, "Onaylandı.", "2022332002", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022332002", _proto_id("YDP-BM", "YDP-3301354"), "YDP-3301354", "3301354", "VERİ YAPILARI VE UYGULAMALARI", 4, "2024-2025 Bahar", 1, "BA", 3.50, 0, None, "ONAYLI_KILITLI", doc_kerem_tr_id, "Onaylandı.", "2022332002", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022332002", _proto_id("YDP-BM", "YDP-3301454"), "YDP-3301454", "3301454", "VERİ TABANI YÖNETİM SİSTEMLERİ", 5, "2025-2026 Güz", 1, "AA", 4.00, 0, None, "ONAYLI_KILITLI", doc_kerem_tr_id, "Onaylandı.", "2022332002", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022332002", _proto_id("YDP-BM", "YDP-3301455"), "YDP-3301455", "3301455", "YAZILIM MÜHENDİSLİĞİ", 4, "2025-2026 Bahar", 1, "BA", 3.50, 0, None, "ONAYLI_KILITLI", doc_kerem_tr_id, "Onaylandı.", "2022332002", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2022332002", _proto_id("YDP-BM", "YDP-3301552"), "YDP-3301552", "3301552", "PROGRAMLAMA DİLİ-3", 5, "2025-2026 Bahar", 1, "BB", 3.00, 0, None, "ONAYLI_KILITLI", doc_kerem_tr_id, "Onaylandı.", "2022332002", "Doç. Dr. İlker Ali ÖZKAN", ts),
        # Zeynep Karaca (YDP - 2023332003): 2 ders tamamlandı, Anadal GANO 2.18 (< 2.30) -> Kritik uyarı!
        ("2023332003", _proto_id("YDP-BM", "YDP-3301156"), "YDP-3301156", "3301156", "BİLGİSAYAR MÜHENDİSLİĞİNE GİRİŞ", 4, "2025-2026 Güz", 1, "CC", 2.00, 0, None, "ONAYLI_KILITLI", None, "Geriye dönük kayıt.", "koordinator", "Doç. Dr. İlker Ali ÖZKAN", ts),
        ("2023332003", _proto_id("YDP-BM", "YDP-3301256"), "YDP-3301256", "3301256", "PROGRAMLAMA DİLİ-1", 4, "2025-2026 Bahar", 1, "CB", 2.50, 0, None, "ONAYLI_KILITLI", None, "Geriye dönük kayıt.", "koordinator", "Doç. Dr. İlker Ali ÖZKAN", ts),
    ]

    for att in attempts_seed:
        db.execute(
            """
            INSERT INTO student_course_attempts (
                student_id, protocol_item_id, slot_code, course_code, course_name,
                ects, term, attempt_no, letter_grade, grade_point, is_exemption,
                exemption_footnote, status, transcript_doc_id, reason,
                submitted_by, reviewed_by, reviewed_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*att, ts, ts),
        )

    # 8. Örnek Ek Belge İsteği
    db.execute(
        """
        INSERT INTO document_requests (
            student_id, doc_type, title, description, due_date, status,
            requested_by, fulfilled_doc_id, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, 'ACIK', ?, NULL, ?, ?)
        """,
        (
            "2022331001",
            "MUAFİYET_FORMU",
            "Özel Şartlı Derslerin Muafiyeti Formu (Dipnot 1)",
            "Elektrik-Elektronik Mühendisliğinden alınan 3302458 Veri Yapıları dersi için imzalı muafiyet formunu yükleyiniz.",
            "18.12.2026",
            "Doç. Dr. İlker Ali ÖZKAN",
            ts,
            ts,
        ),
    )

    # 9. Kalıcı Örnek Mesajlar
    db.execute(
        """
        INSERT INTO messages (
            student_id, sender_id, sender_name, sender_role, body,
            attachment_doc_id, is_read_by_student, is_read_by_coordinator, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, 1, 1, ?)
        """,
        (
            "2022331001",
            "koordinator",
            "Doç. Dr. İlker Ali ÖZKAN",
            "coordinator",
            "Merhaba Karima, 2025-2026 Bahar dönemi transkriptin onaylandı. 3301552 Programlama Dili-3 not bildirimini inceleme listesine aldım.",
            doc_ayse_tr_id,
            ts,
        ),
    )
    db.execute(
        """
        INSERT INTO messages (
            student_id, sender_id, sender_name, sender_role, body,
            attachment_doc_id, is_read_by_student, is_read_by_coordinator, created_at
        ) VALUES (?, ?, ?, ?, ?, NULL, 1, 0, ?)
        """,
        (
            "2022331001",
            "2022331001",
            "Karima Zoubir",
            "student",
            "Teşekkür ederim hocam, 2026-2027 Güz dönemi için 5. yarıyıl teknik seçmeli yuvama 3301571 Makine Öğrenmesi dersini ekledim.",
            ts,
        ),
    )

    # 10. Başlangıç Yönerge Kontrolleri (v1 sürümü ile anlık görüntü)
    for sid in ("2022331001", "2022332002", "2023332003"):
        evaluate_rules_for_student(
            db,
            sid,
            term="2025-2026 Bahar",
            checked_by="Doç. Dr. İlker Ali ÖZKAN",
            persist=True,
        )

    # 11. Değiştirilemez İlk İşlem Geçmişi Kayıtları
    write_audit_log(
        db,
        actor=system_actor,
        action="YONERGE_SURUMU_OLUSTURULDU",
        entity_type="rule_version",
        entity_id=cap_rv_id,
        new_value={"program_type": "CAP", "version_no": 1, "rules": cap_rules_v1},
        reason="Resmi Selçuk Üniversitesi ÇAP Yönergesi v1 tanımlandı.",
    )
    write_audit_log(
        db,
        actor=system_actor,
        action="YONERGE_SURUMU_OLUSTURULDU",
        entity_type="rule_version",
        entity_id=ydp_rv_id,
        new_value={"program_type": "YDP", "version_no": 1, "rules": ydp_rules_v1},
        reason="Resmi Selçuk Üniversitesi Yandal Yönergesi v1 tanımlandı.",
    )
    write_audit_log(
        db,
        actor={"username": "koordinator", "full_name": "Doç. Dr. İlker Ali ÖZKAN", "role": "coordinator"},
        action="DERS_MUAFİYET_ONAYLANDI",
        entity_type="student_course_attempt",
        entity_id="3301354",
        student_id="2022331001",
        old_value={"status": "ONAY_BEKLIYOR"},
        new_value={"status": "ONAYLI_KILITLI", "letter_grade": "MUAF", "footnote": 1},
        reason="EE 3302458 Veri Yapıları dersi ile Protokol Dipnot 1 muafiyeti onaylandı.",
    )
