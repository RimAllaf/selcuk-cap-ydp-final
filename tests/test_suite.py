"""Otomatik fonksiyonel ve güvenlik / sızma testi paketi (yerel test ortamı için)."""

from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.seed import _make_minimal_pdf
from app.server import create_server, rate_limiter


def _multipart_body(fields: dict[str, str], filename: str, content: bytes, mime: str = "application/pdf") -> tuple[str, bytes]:
    boundary = "----SelcukTestBoundary98765"
    lines: list[bytes] = []
    for k, v in fields.items():
        lines.append(f"--{boundary}\r\n".encode())
        lines.append(f'Content-Disposition: form-data; name="{k}"\r\n\r\n'.encode())
        lines.append(f"{v}\r\n".encode("utf-8"))
    lines.append(f"--{boundary}\r\n".encode())
    lines.append(f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode("utf-8"))
    lines.append(f"Content-Type: {mime}\r\n\r\n".encode())
    lines.append(content + b"\r\n")
    lines.append(f"--{boundary}--\r\n".encode())
    return f"multipart/form-data; boundary={boundary}", b"".join(lines)


class Client:
    def __init__(self, port: int):
        self.port = port
        self.cookie = ""
        self.csrf = ""

    def request(self, method: str, path: str, body=None, headers=None) -> tuple[int, dict, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = dict(headers or {})
        if self.cookie:
            hdrs["Cookie"] = self.cookie
        if method not in ("GET", "HEAD") and self.csrf and "X-CSRF-Token" not in hdrs:
            hdrs["X-CSRF-Token"] = self.csrf
        if isinstance(body, dict):
            hdrs["Content-Type"] = "application/json"
            payload = json.dumps(body).encode("utf-8")
        elif isinstance(body, bytes):
            payload = body
        else:
            payload = None
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        resp_headers = {k.lower(): v for k, v in resp.getheaders()}
        if "set-cookie" in resp_headers:
            sc = resp_headers["set-cookie"].split(";")[0]
            self.cookie = "" if sc.endswith("=") else sc
        conn.close()
        return resp.status, resp_headers, raw

    def login(self, username: str, password: str) -> tuple[int, dict]:
        st, _, raw = self.request("POST", "/api/login", {"username": username, "password": password})
        data = json.loads(raw.decode("utf-8"))
        if st == 200:
            self.csrf = data.get("csrf_token", "")
        return st, data


class CapYdpFullSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmpdir.name) / "test.sqlite3"
        cls.server = create_server(host="127.0.0.1", port=0, db_path=cls.db_path, database_url="")
        cls.port = cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmpdir.cleanup()

    def setUp(self) -> None:
        rate_limiter.reset()

    def test_01_health_and_public_vs_protected_static(self) -> None:
        c = Client(self.port)
        st, _, raw = c.request("GET", "/health")
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw)["database_connected"])

        # Halka açık yönerge herkese açık
        st, _, _ = c.request("GET", "/public_docs/cift_anadal_yonergesi.pdf")
        self.assertEqual(st, 200)

        # Kaynak kod ve DB engelli (path traversal / source leak testi)
        for forbidden_path in ("/server.py", "/app/server.py", "/data/cap_ydp.sqlite3", "/../server.py"):
            st, _, _ = c.request("GET", forbidden_path)
            self.assertIn(st, (400, 404))

        # Girişsiz korumalı sayfa yönlendirilir, API 401 döner
        st, _, _ = c.request("GET", "/coordinator.html")
        self.assertEqual(st, 302)
        st, _, _ = c.request("GET", "/api/overview")
        self.assertEqual(st, 401)

    def test_02_rbac_and_403_page_and_chair_readonly(self) -> None:
        # Öğrenci başka öğrencinin kaydına ve koordinatör/başkan sayfalarına erişemez
        stu = Client(self.port)
        st, _ = stu.login("2022331001", "Slk!Cap2022#91")
        self.assertEqual(st, 200)

        st, _, raw = stu.request("GET", "/coordinator.html")
        self.assertEqual(st, 403)
        self.assertIn("Erişim Yetkiniz Yok", raw.decode("utf-8"))

        st, _, _ = stu.request("GET", "/api/students/2022332002")
        self.assertEqual(st, 403)

        st, _, _ = stu.request("GET", "/api/audit-logs")
        self.assertEqual(st, 403)

        # Bölüm başkanı salt-okunur: okuyabilir ama hiçbir şey yazamaz!
        chair = Client(self.port)
        st, _ = chair.login("baskan", "Slk!Baskan#2026")
        self.assertEqual(st, 200)
        st, _, _ = chair.request("GET", "/api/overview")
        self.assertEqual(st, 200)
        st, _, _ = chair.request("GET", "/api/audit-logs")
        self.assertEqual(st, 200)
        st, _, _ = chair.request("POST", "/api/students", {"student_id": "999", "full_name": "X", "program_type": "CAP", "major_dept": "EE"})
        self.assertEqual(st, 403)
        st, _, _ = chair.request("POST", "/api/students/2022331001/messages", {"body": "Yasak mesaj"})
        self.assertEqual(st, 403)
        st, _, _ = chair.request("DELETE", "/api/students/2022331001")
        self.assertEqual(st, 405)

    def test_03_csrf_and_lockout_security(self) -> None:
        koord = Client(self.port)
        st, _ = koord.login("koordinator", "Slk!Koord#2026")
        self.assertEqual(st, 200)

        # CSRF başlığı olmadan yazma reddedilir (403)
        st, _, _ = koord.request("POST", "/api/document-requests", {"student_id": "2022331001", "title": "Test"}, headers={"X-CSRF-Token": "yanlis-token"})
        self.assertEqual(st, 403)

        # 5 hatalı giriş sonrası hesap kilidi (429)
        attacker = Client(self.port)
        for i in range(4):
            st, _ = attacker.login("2023332003", "YanlisSifre!1")
            self.assertEqual(st, 401)
        st, _ = attacker.login("2023332003", "YanlisSifre!1")
        self.assertEqual(st, 429)

    def test_04_malicious_upload_blocked_and_versioned_upload_works(self) -> None:
        stu = Client(self.port)
        stu.login("2022331001", "Slk!Cap2022#91")

        # 1. Sahte PDF (magic byte yok) -> 400
        ct, body = _multipart_body({"doc_type": "DONEM_SONU_TRANSKRIPT"}, "sahte.pdf", b"not a real pdf")
        st, _, _ = stu.request("POST", "/api/documents/upload", body, headers={"Content-Type": ct})
        self.assertEqual(st, 400)

        # 2. Zararlı JavaScript içeren PDF -> 400
        bad_pdf = _make_minimal_pdf("Test", "Bad").replace(b"%%EOF", b"/JavaScript (alert(1))\n%%EOF")
        ct, body = _multipart_body({"doc_type": "DONEM_SONU_TRANSKRIPT"}, "zararli.pdf", bad_pdf)
        st, _, _ = stu.request("POST", "/api/documents/upload", body, headers={"Content-Type": ct})
        self.assertEqual(st, 400)

        # 3. Geçerli temiz PDF v1 -> 201 ve v2 sürümleme -> 201
        good_pdf = _make_minimal_pdf("SELCUK TRANSKRIPT", "2026-2027 Guz")
        ct, body = _multipart_body({"doc_type": "DONEM_SONU_TRANSKRIPT", "term": "2026-2027 Güz"}, "tr_v1.pdf", good_pdf)
        st, _, raw = stu.request("POST", "/api/documents/upload", body, headers={"Content-Type": ct})
        self.assertEqual(st, 201)
        doc1 = json.loads(raw)["document"]
        self.assertEqual(doc1["version_no"], 1)

        ct, body = _multipart_body({"doc_type": "DONEM_SONU_TRANSKRIPT", "term": "2026-2027 Güz", "doc_group_id": doc1["doc_group_id"]}, "tr_v2.pdf", good_pdf)
        st, _, raw = stu.request("POST", "/api/documents/upload", body, headers={"Content-Type": ct})
        self.assertEqual(st, 201)
        doc2 = json.loads(raw)["document"]
        self.assertEqual(doc2["version_no"], 2)

        # IDOR testi: başka öğrenci bu belgeyi indiremez (403)
        other = Client(self.port)
        other.login("2022332002", "Slk!Ydp2022#84")
        st, _, _ = other.request("GET", f"/api/documents/{doc2['id']}/download")
        self.assertEqual(st, 403)

    def test_05_versioned_rules_preserve_history_and_transcript_mandatory(self) -> None:
        stu = Client(self.port)
        stu.login("2022331001", "Slk!Cap2022#91")

        # Transkript olmadan harf notu gönderilemez (400)
        st, _, _ = stu.request(
            "POST",
            "/api/students/2022331001/courses",
            {"course_code": "3301553", "course_name": "VERİ HABERLEŞMESİ VE AĞLAR", "ects": 5, "term": "2026-2027 Güz", "letter_grade": "AA"},
        )
        self.assertEqual(st, 400)

        # Koordinatör yeni yönerge sürümü (v2) ekler -> eski kontroller v1 olarak kalır!
        koord = Client(self.port)
        koord.login("koordinator", "Slk!Koord#2026")
        st, _, raw = koord.request(
            "POST",
            "/api/rules",
            {
                "program_type": "CAP",
                "title": "ÇAP Yönergesi Test Güncellemesi",
                "effective_date": "14.12.2026",
                "senate_ref": "Senato 2026-99",
                "article_ref": "Madde 8-(1)/c",
                "change_reason": "Sunum senaryosu için sürüm testi",
                "rules": {"grad_min_major_gano": 3.50, "single_drop_major_gano": 2.50, "second_drop_major_gano": 2.72, "protocol_total_ects": 135, "max_consecutive_no_course_terms": 2},
            },
        )
        self.assertEqual(st, 201)
        self.assertEqual(json.loads(raw)["version_no"], 2)

        # Yeni kontrol çalıştır -> v2 uyarısı üretir (3.34 < 3.50), eski v1 kontrolü bozulmaz!
        st, _, raw = koord.request("POST", "/api/students/2022331001/rule-check", {"term": "2026-2027 Güz"})
        self.assertEqual(st, 201)
        self.assertEqual(json.loads(raw)["rule_check"]["overall_status"], "UYARI")

        _, _, det_raw = koord.request("GET", "/api/students/2022331001")
        checks = json.loads(det_raw)["rule_checks"]
        versions_seen = {c["rule_version_snapshot"]["version_no"] for c in checks}
        self.assertIn(1, versions_seen)
        self.assertIn(2, versions_seen)

    def test_06_extended_security_and_business_logic(self) -> None:
        koord = Client(self.port)
        koord.login("koordinator", "Slk!Koord#2026")
        stu1 = Client(self.port)
        stu1.login("2022331001", "Slk!Cap2022#91")
        stu2 = Client(self.port)
        stu2.login("2022332002", "Slk!Ydp2022#84")

        # 1. PUT ve OPTIONS ham 501 yerine temiz JSON 405 döner
        st, _, raw = koord.request("PUT", "/api/students/2022331001", {"major_gano": 3.5})
        self.assertEqual(st, 405)
        self.assertIn("error", json.loads(raw))
        st, _, raw = koord.request("OPTIONS", "/api/students/2022331001")
        self.assertEqual(st, 405)
        self.assertIn("error", json.loads(raw))

        # 2. EK_BELGE türündeki belge transkript yerine kullanılamaz (400)
        good_pdf = _make_minimal_pdf("EK BELGE", "Test")
        ct, body = _multipart_body({"doc_type": "EK_BELGE", "term": "2026-2027 Güz"}, "ek.pdf", good_pdf)
        st, _, raw = stu1.request("POST", "/api/documents/upload", body, headers={"Content-Type": ct})
        self.assertEqual(st, 201)
        ek_doc_id = json.loads(raw)["document"]["id"]
        st, _, _ = stu1.request(
            "POST",
            "/api/students/2022331001/courses",
            {"course_code": "3301652", "course_name": "OTOMATA", "ects": 4, "term": "2026-2027 Güz", "letter_grade": "AA", "transcript_doc_id": ek_doc_id},
        )
        self.assertEqual(st, 400)

        # 3. resubmit IDOR: Öğrenci 1, Öğrenci 2'nin transkriptini resubmit'te kullanamaz (403)
        _, _, det2 = stu2.request("GET", "/api/students/2022332002")
        det2_json = json.loads(det2)
        stu2_tr_id = next(d["id"] for d in det2_json["documents"] if d["doc_type"] == "DONEM_SONU_TRANSKRIPT")
        stu2_group = det2_json["documents"][0]["doc_group_id"]
        _, _, det1 = stu1.request("GET", "/api/students/2022331001")
        pending_att_id = next(a["id"] for a in json.loads(det1)["attempts"] if a["status"] == "ONAY_BEKLIYOR")
        st, _, _ = stu1.request(
            "PATCH",
            f"/api/courses/{pending_att_id}/resubmit",
            {"letter_grade": "AA", "transcript_doc_id": stu2_tr_id},
        )
        self.assertEqual(st, 403)

        # 3b. Belge grubu (doc_group_id) ve ek belge talebi (request_id) çapraz öğrenci sahiplik kontrolü (403)
        ct, body = _multipart_body({"doc_type": "EK_BELGE", "doc_group_id": stu2_group}, "idor_grp.pdf", good_pdf)
        st, _, _ = stu1.request("POST", "/api/documents/upload", body, headers={"Content-Type": ct})
        self.assertEqual(st, 403)

        # 4. Onaylı/kilitli belgeye tekrar onay/ret (409) ve öğrenci yeni sürüm yüklemesi (409) engelli
        st, _, _ = koord.request("PATCH", f"/api/documents/{ek_doc_id}/review", {"action": "approve"})
        self.assertEqual(st, 200)
        st, _, _ = koord.request("PATCH", f"/api/documents/{ek_doc_id}/review", {"action": "reject", "note": "Deneme"})
        self.assertEqual(st, 409)
        _, _, det1_after = stu1.request("GET", "/api/students/2022331001")
        ek_group = next(d["doc_group_id"] for d in json.loads(det1_after)["documents"] if d["id"] == ek_doc_id)
        ct, body = _multipart_body({"doc_type": "EK_BELGE", "doc_group_id": ek_group}, "ek2.pdf", good_pdf)
        st, _, _ = stu1.request("POST", "/api/documents/upload", body, headers={"Content-Type": ct})
        self.assertEqual(st, 409)

        # 5. Program türüne aykırı karar (YDP->MEZUNIYET ve CAP->YANDAL_SERTIFIKASI -> 400), çift aktif karar engelli (409)
        st, _, _ = koord.request("POST", "/api/students/2022332002/decisions", {"decision_type": "MEZUNIYET", "reason": "Test"})
        self.assertEqual(st, 400)
        st, _, _ = koord.request("POST", "/api/students/2022331001/decisions", {"decision_type": "YANDAL_SERTIFIKASI", "reason": "Test"})
        self.assertEqual(st, 400)
        st, _, raw = koord.request("POST", "/api/students/2022332002/decisions", {"decision_type": "YANDAL_SERTIFIKASI", "reason": "30 AKTS tamamlandı"})
        self.assertEqual(st, 201)
        st, _, _ = koord.request("POST", "/api/students/2022332002/decisions", {"decision_type": "KAYIT_SILME", "reason": "Çift karar testi"})
        self.assertEqual(st, 409)

        # 6. Sınır dışı GANO (500 değil 400) ve zayıf şifre (400) doğrulaması
        st, _, _ = koord.request("PATCH", "/api/students/2022331001", {"major_gano": 5.50, "reason": "Geçersiz GANO testi"})
        self.assertEqual(st, 400)
        st, _, _ = koord.request(
            "POST",
            "/api/students",
            {
                "student_id": "2024998888",
                "full_name": "Zayıf Şifre Testi",
                "program_type": "CAP",
                "major_dept": "Elektrik-Elektronik Mühendisliği",
                "major_gano": 3.20,
                "password": "password",
            },
        )
        self.assertEqual(st, 400)

        # 7. CSV ile güçlü şifreli öğrenci aktarımı doğrudan giriş yapabilir
        csv_text = "student_id,full_name,program_type,major_dept,admission_term,major_gano,password\n2024999001,Deneme Csv,CAP,Elektrik-Elektronik Mühendisliği,2026-2027 Güz,3.40,Slk!Csv2026#99"
        st, _, raw = koord.request("POST", "/api/import/csv", {"mode": "students", "csv_text": csv_text, "reason": "CSV testi"})
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw)["imported"], 1)
        csv_stu = Client(self.port)
        st, _ = csv_stu.login("2024999001", "Slk!Csv2026#99")
        self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
