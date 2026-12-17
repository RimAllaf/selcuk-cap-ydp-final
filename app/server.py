"""Selçuk Üniversitesi ÇAP/YDP Öğrenci Takip Otomasyonu - HTTP ve API Sunucusu."""

from __future__ import annotations

import csv
import io
import json
import os
import queue
import re
import secrets
import threading
import time
import traceback
from email.parser import BytesParser
from email.policy import default as email_default_policy
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from app.db import DATABASE_URL, ROOT_DIR, ensure_database_config, get_db, init_schema
from app.rules import (
    LETTER_GRADE_POINTS,
    compute_student_academic_summary,
    evaluate_rules_for_student,
    grade_to_point,
)
from app.security import (
    MAX_UPLOAD_BYTES,
    SESSION_TTL_SECONDS,
    LoginRateLimiter,
    hash_password,
    is_strong_password,
    now_tr_str,
    sanitize_filename,
    today_tr_str,
    validate_upload,
    verify_csrf,
    verify_password,
    write_audit_log,
)
from app.seed import seed_if_empty

# Global SSE aboneleri ve oran sınırlayıcı
_sse_lock = threading.Lock()
_sse_subscribers: dict[queue.Queue, dict[str, Any]] = {}
rate_limiter = LoginRateLimiter()

# Statik dosya beyaz listesi (kaynak kod, veritabanı, gizli dizin erişimi engelli)
STATIC_EXTENSIONS = {
    ".html",
    ".css",
    ".js",
    ".png",
    ".jpg",
    ".jpeg",
    ".svg",
    ".ico",
    ".pdf",
    ".docx",
    ".woff",
    ".woff2",
}
ALLOWED_PUBLIC_PREFIXES = ("static/", "assets/", "public_docs/")
PROTECTED_PAGES = {
    "/student.html": {"student"},
    "/coordinator.html": {"coordinator"},
    "/chair.html": {"chair"},
    "/print-form01.html": {"student", "coordinator", "chair"},
}
PUBLIC_PAGES = {"/", "/index.html", "/guide.html"}

FORBIDDEN_HTML = """<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Erişim Yetkiniz Yok (403) | Selçuk Üniversitesi ÇAP/YDP</title>
<style>
  body { margin:0; font-family:'Segoe UI',system-ui,sans-serif; background:#f4f6fa; color:#0f172a; display:flex; min-height:100vh; align-items:center; justify-content:center; padding:24px; }
  .card { max-width:520px; width:100%; background:#fff; border-top:5px solid #d4a017; border-radius:12px; box-shadow:0 12px 32px rgba(11,37,69,.12); padding:32px; text-align:center; }
  .badge { display:inline-block; background:#0b2545; color:#f2c12e; font-weight:700; font-size:13px; padding:6px 14px; border-radius:999px; letter-spacing:.4px; }
  h1 { color:#0b2545; font-size:22px; margin:16px 0 8px; }
  p { color:#475569; font-size:14.5px; line-height:1.6; margin:0 0 22px; }
  .actions { display:flex; gap:10px; justify-content:center; flex-wrap:wrap; }
  a { text-decoration:none; padding:10px 18px; border-radius:8px; font-weight:600; font-size:14px; }
  .primary { background:#0b2545; color:#fff; }
  .secondary { background:#eef2f7; color:#0b2545; }
</style>
</head>
<body>
  <div class="card">
    <span class="badge">HTTP 403 · ERİŞİM ENGELLENDİ</span>
    <h1>Bu Sayfaya Erişim Yetkiniz Yok</h1>
    <p>Oturum açtığınız kullanıcı rolü bu sayfayı görüntülemek için yetkili değildir. Yetkisiz erişim girişimi sunucu tarafında engellenmiştir.</p>
    <div class="actions">
      <a class="primary" href="{home_href}">Kendi Panelime Dön</a>
      <a class="secondary" href="/index.html">Giriş Sayfası</a>
    </div>
  </div>
</body>
</html>
"""


def broadcast_event(event_type: str, payload: dict[str, Any], target_student_id: str | None = None) -> None:
    """Bağlı ve yetkili SSE istemcilerine gerçek zamanlı olay yayınlar."""
    with _sse_lock:
        for ch, user_info in list(_sse_subscribers.items()):
            role = user_info.get("role")
            if role == "student" and target_student_id and user_info.get("student_id") != target_student_id:
                continue
            try:
                ch.put_nowait((event_type, payload))
            except queue.Full:
                pass


def _role_home(role: str) -> str:
    return {
        "coordinator": "/coordinator.html",
        "chair": "/chair.html",
        "student": "/student.html",
    }.get(role, "/index.html")


def _extract_multipart_form(content_type: str, raw_body: bytes) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    """Standart kütüphane email.parser ile multipart/form-data alanlarını ve dosyalarını ayrıştırır."""
    header_bytes = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8", errors="ignore")
    msg = BytesParser(policy=email_default_policy).parsebytes(header_bytes + raw_body)
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    if not msg.is_multipart():
        return fields, files
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename is not None:
            files[name] = (filename, payload)
        else:
            fields[name] = payload.decode("utf-8", errors="replace")
    return fields, files


class AppHandler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    db_path: Path | None = None
    database_url: str | None = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT_DIR), **kwargs)

    def log_message(self, format: str, *args) -> None:
        if os.getenv("QUIET_SERVER", "") != "1":
            super().log_message(format, *args)

    def _db(self):
        return get_db(db_path=self.db_path, database_url=self.database_url)

    def _client_ip(self) -> str:
        fwd = self.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        return fwd or (self.client_address[0] if self.client_address else "unknown")

    def _is_https(self) -> bool:
        return self.headers.get("X-Forwarded-Proto", "").lower() == "https"

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdnjs.cloudflare.com; "
            "font-src 'self' https://fonts.gstatic.com https://cdnjs.cloudflare.com data:; "
            "img-src 'self' data:; "
            "script-src 'self'; "
            "connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_json(self, status: int, body: Any, extra_headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if status >= 400:
            self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        if status >= 400:
            self.send_header("Connection", "close")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def send_html(self, status: int, html: str) -> None:
        raw = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_body(self, max_bytes: int = MAX_UPLOAD_BYTES + 1024 * 1024) -> bytes | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_json(400, {"error": "Geçersiz içerik uzunluğu başlığı."})
            return None
        if length < 0 or length > max_bytes:
            self.send_json(413, {"error": "İstek boyutu izin verilen sınırı aşıyor."})
            return None
        return self.rfile.read(length) if length > 0 else b""

    def _read_json(self) -> dict[str, Any] | None:
        raw = self._read_body(max_bytes=2 * 1024 * 1024)
        if raw is None:
            return None
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                self.send_json(400, {"error": "JSON nesnesi bekleniyordu."})
                return None
            return data
        except Exception:
            self.send_json(400, {"error": "Geçersiz JSON verisi."})
            return None

    def _current_session(self) -> dict[str, Any] | None:
        cookie_hdr = self.headers.get("Cookie", "")
        if not cookie_hdr:
            return None
        try:
            cookie = SimpleCookie()
            cookie.load(cookie_hdr)
            if "session" not in cookie:
                return None
            token = cookie["session"].value
        except Exception:
            return None
        if not token:
            return None

        with self._db() as db:
            row = db.fetchone(
                """
                SELECT s.token, s.csrf_token, s.expires_at,
                       u.id, u.username, u.role, u.full_name, u.email, u.student_id, u.is_active
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ?
                """,
                (token,),
            )
            if not row or not row["is_active"]:
                return None
            if float(row["expires_at"]) <= time.time():
                db.execute("DELETE FROM sessions WHERE token = ?", (token,))
                return None
            return row

    def _require_auth(self, roles: set[str] | None = None, check_csrf: bool = False) -> dict[str, Any] | None:
        sess = self._current_session()
        if not sess:
            self.send_json(401, {"error": "Oturum açmanız gerekmektedir."})
            return None
        if roles is not None and sess["role"] not in roles:
            self.send_json(403, {"error": "Bu işlem için yetkiniz bulunmamaktadır."})
            return None
        if check_csrf:
            provided = self.headers.get("X-CSRF-Token", "").strip()
            if not verify_csrf(sess["csrf_token"], provided):
                self.send_json(403, {"error": "Güvenlik doğrulaması (CSRF) başarısız. Sayfayı yenileyip tekrar deneyiniz."})
                return None
        return sess

    def _can_access_student(self, user: dict[str, Any], student_id: str) -> bool:
        if user["role"] in ("coordinator", "chair"):
            return True
        return user["role"] == "student" and user["student_id"] == student_id

    # ------------------------------------------------------------------
    # HTTP METHOD ROUTERS
    # ------------------------------------------------------------------
    def do_GET(self) -> None:
        try:
            self._handle_get()
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "Sunucu tarafında beklenmeyen bir hata oluştu."})

    def do_POST(self) -> None:
        try:
            self._handle_post()
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "Sunucu tarafında beklenmeyen bir hata oluştu."})

    def do_PATCH(self) -> None:
        try:
            self._handle_patch()
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "Sunucu tarafında beklenmeyen bir hata oluştu."})

    def do_DELETE(self) -> None:
        # Hiçbir kayıt silinemez! (Madde 4)
        self.send_json(
            405,
            {"error": "Bu sistemde kayıt silme desteklenmemektedir. İptal veya arşivleme işlemi kullanınız."},
        )

    def do_PUT(self) -> None:
        self.send_json(405, {"error": "Bu HTTP yöntemi (PUT) desteklenmemektedir. Güncelleme için PATCH kullanınız."})

    def do_OPTIONS(self) -> None:
        self.send_json(405, {"error": "Bu HTTP yöntemi desteklenmemektedir."})

    # ------------------------------------------------------------------
    # GET ROUTES
    # ------------------------------------------------------------------
    def _handle_get(self) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        qs = parse_qs(parsed.query)

        if path in ("/health", "/api/health"):
            try:
                with self._db() as db:
                    db.fetchone("SELECT 1 AS ok")
                self.send_json(
                    200,
                    {
                        "status": "healthy",
                        "database": "postgresql" if (self.database_url or DATABASE_URL) else "sqlite",
                        "database_connected": True,
                        "time_tr": now_tr_str(),
                    },
                )
            except Exception:
                self.send_json(503, {"status": "database_error", "database_connected": False})
            return

        if path.startswith("/api/"):
            self._handle_api_get(path, qs)
            return

        # Korumalı HTML sayfalarında sunucu tarafı rol denetimi ve düzgün 403 sayfası
        if path in PROTECTED_PAGES:
            sess = self._current_session()
            if not sess:
                self.send_response(302)
                self.send_header("Location", "/index.html")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if sess["role"] not in PROTECTED_PAGES[path]:
                self.send_html(403, FORBIDDEN_HTML.replace("{home_href}", _role_home(sess["role"])))
                return
            # print-form01.html öğrenci sahiplik kontrolü
            if path == "/print-form01.html" and sess["role"] == "student":
                req_sid = qs.get("student_id", [sess["student_id"]])[0]
                if req_sid != sess["student_id"]:
                    self.send_html(403, FORBIDDEN_HTML.replace("{home_href}", "/student.html"))
                    return

        # Statik dosya servisi (yalnızca beyaz liste!)
        rel = path.lstrip("/") or "index.html"
        if rel == "":
            rel = "index.html"
        target = (ROOT_DIR / rel).resolve()
        if ROOT_DIR not in target.parents or not target.is_file():
            self.send_json(404, {"error": "İstenen kaynak bulunamadı."})
            return

        parts = Path(rel).parts
        if any(p.startswith(".") for p in parts):
            self.send_json(404, {"error": "İstenen kaynak bulunamadı."})
            return

        is_allowed_root_html = len(parts) == 1 and ("/" + rel in PUBLIC_PAGES or "/" + rel in PROTECTED_PAGES)
        is_allowed_subdir = any(rel.startswith(pref) for pref in ALLOWED_PUBLIC_PREFIXES)
        if not (is_allowed_root_html or is_allowed_subdir):
            self.send_json(404, {"error": "İstenen kaynak bulunamadı."})
            return

        if target.suffix.lower() not in STATIC_EXTENSIONS:
            self.send_json(404, {"error": "İstenen kaynak bulunamadı."})
            return

        super().do_GET()

    def _handle_api_get(self, path: str, qs: dict[str, list[str]]) -> None:
        if path == "/api/me":
            sess = self._require_auth()
            if not sess:
                return
            self.send_json(
                200,
                {
                    "id": sess["id"],
                    "username": sess["username"],
                    "role": sess["role"],
                    "full_name": sess["full_name"],
                    "email": sess["email"],
                    "student_id": sess["student_id"],
                    "csrf_token": sess["csrf_token"],
                },
            )
            return

        if path == "/api/events":
            sess = self._require_auth()
            if not sess:
                return
            ch: queue.Queue = queue.Queue(maxsize=50)
            user_info = {"role": sess["role"], "student_id": sess["student_id"], "username": sess["username"]}
            with _sse_lock:
                _sse_subscribers[ch] = user_info
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(b'event: connected\ndata: {"status":"connected"}\n\n')
                self.wfile.flush()
                while self._current_session():
                    try:
                        ev_type, payload = ch.get(timeout=15)
                        msg = f"event: {ev_type}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                        self.wfile.write(msg.encode("utf-8"))
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                with _sse_lock:
                    _sse_subscribers.pop(ch, None)
                self.close_connection = True
            return

        if path == "/api/overview":
            sess = self._require_auth(roles={"coordinator", "chair"})
            if not sess:
                return
            with self._db() as db:
                students = db.fetchall("SELECT * FROM students ORDER BY created_at DESC, student_id ASC")
                enriched = []
                total_pending_courses = 0
                total_pending_docs = 0
                total_unread_msgs = 0
                total_critical = 0

                for st in students:
                    sid = st["student_id"]
                    summary = compute_student_academic_summary(db, sid)
                    last_check = db.fetchone(
                        "SELECT * FROM rule_checks WHERE student_id = ? ORDER BY id DESC LIMIT 1",
                        (sid,),
                    )
                    pending_docs = db.fetchone(
                        "SELECT COUNT(*) AS c FROM documents WHERE student_id = ? AND is_latest = 1 AND status = 'ONAY_BEKLIYOR'",
                        (sid,),
                    )["c"]
                    unread_msgs = db.fetchone(
                        "SELECT COUNT(*) AS c FROM messages WHERE student_id = ? AND sender_role = 'student' AND is_read_by_coordinator = 0",
                        (sid,),
                    )["c"]
                    overall = last_check["overall_status"] if last_check else "UYGUN"
                    warnings = json.loads(last_check["warnings_json"]) if last_check else []

                    total_pending_courses += summary["pending_count"]
                    total_pending_docs += pending_docs
                    total_unread_msgs += unread_msgs
                    if overall == "KRITIK":
                        total_critical += 1

                    enriched.append(
                        {
                            **st,
                            "completed_ects": summary["completed_ects"],
                            "required_ects": summary["required_ects"],
                            "remaining_ects": summary["remaining_ects"],
                            "completed_courses": summary["completed_courses"],
                            "required_courses": summary["required_courses"],
                            "progress_pct": summary["progress_pct"],
                            "program_gano": summary["program_gano"],
                            "pending_courses": summary["pending_count"],
                            "pending_docs": pending_docs,
                            "unread_messages": unread_msgs,
                            "overall_status": overall,
                            "warnings": warnings,
                        }
                    )

                active_cap_rule = db.fetchone(
                    "SELECT * FROM rule_versions WHERE program_type = 'CAP' AND is_active = 1 ORDER BY version_no DESC LIMIT 1"
                )
                active_ydp_rule = db.fetchone(
                    "SELECT * FROM rule_versions WHERE program_type = 'YDP' AND is_active = 1 ORDER BY version_no DESC LIMIT 1"
                )
                curr_versions = db.fetchall("SELECT * FROM curriculum_versions ORDER BY id DESC")

                self.send_json(
                    200,
                    {
                        "stats": {
                            "total_students": len(enriched),
                            "cap_students": sum(1 for s in enriched if s["program_type"] == "CAP"),
                            "ydp_students": sum(1 for s in enriched if s["program_type"] == "YDP"),
                            "pending_courses": total_pending_courses,
                            "pending_docs": total_pending_docs,
                            "unread_messages": total_unread_msgs,
                            "critical_warnings": total_critical,
                            "curriculum_versions": len(curr_versions),
                        },
                        "students": enriched,
                        "active_rules": {
                            "CAP": {**active_cap_rule, "rules": json.loads(active_cap_rule["rules_json"])} if active_cap_rule else None,
                            "YDP": {**active_ydp_rule, "rules": json.loads(active_ydp_rule["rules_json"])} if active_ydp_rule else None,
                        },
                    },
                )
            return

        if path == "/api/students":
            sess = self._require_auth()
            if not sess:
                return
            with self._db() as db:
                if sess["role"] == "student":
                    rows = db.fetchall("SELECT * FROM students WHERE student_id = ?", (sess["student_id"],))
                else:
                    rows = db.fetchall("SELECT * FROM students ORDER BY student_id ASC")
            self.send_json(200, {"students": rows})
            return

        m_st = re.fullmatch(r"/api/students/([A-Za-z0-9_-]+)", path)
        if m_st:
            sess = self._require_auth()
            if not sess:
                return
            sid = m_st.group(1)
            if not self._can_access_student(sess, sid):
                self.send_json(403, {"error": "Başka bir öğrencinin kayıtlarına erişim yetkiniz yoktur."})
                return
            with self._db() as db:
                student = db.fetchone("SELECT * FROM students WHERE student_id = ?", (sid,))
                if not student:
                    self.send_json(404, {"error": "Öğrenci kaydı bulunamadı."})
                    return
                summary = compute_student_academic_summary(db, sid)
                docs = db.fetchall(
                    """
                    SELECT id, doc_group_id, version_no, is_latest, student_id, doc_type, term,
                           original_name, mime_type, size_bytes, sha256, status, review_note,
                           request_id, uploaded_by, reviewed_by, reviewed_at, created_at
                    FROM documents
                    WHERE student_id = ?
                    ORDER BY doc_group_id ASC, version_no DESC
                    """,
                    (sid,),
                )
                doc_reqs = db.fetchall(
                    "SELECT * FROM document_requests WHERE student_id = ? ORDER BY id DESC",
                    (sid,),
                )
                msgs = db.fetchall(
                    """
                    SELECT m.*, d.original_name AS attachment_name, d.mime_type AS attachment_mime
                    FROM messages m
                    LEFT JOIN documents d ON d.id = m.attachment_doc_id
                    WHERE m.student_id = ?
                    ORDER BY m.id ASC
                    """,
                    (sid,),
                )
                checks = db.fetchall(
                    "SELECT * FROM rule_checks WHERE student_id = ? ORDER BY id DESC LIMIT 30",
                    (sid,),
                )
                for chk in checks:
                    chk["rule_version_snapshot"] = json.loads(chk["rule_version_snapshot_json"])
                    chk["warnings"] = json.loads(chk["warnings_json"])
                decisions = db.fetchall(
                    "SELECT * FROM decisions WHERE student_id = ? ORDER BY id DESC",
                    (sid,),
                )
                live_check = evaluate_rules_for_student(
                    db, sid, term="Anlık Değerlendirme", checked_by="sistem", persist=False
                )
                self.send_json(
                    200,
                    {
                        "student": student,
                        "summary": {
                            "completed_ects": summary["completed_ects"],
                            "required_ects": summary["required_ects"],
                            "remaining_ects": summary["remaining_ects"],
                            "completed_courses": summary["completed_courses"],
                            "required_courses": summary["required_courses"],
                            "remaining_courses": summary["remaining_courses"],
                            "progress_pct": summary["progress_pct"],
                            "program_gano": summary["program_gano"],
                            "pending_count": summary["pending_count"],
                            "completed_keys": summary["completed_keys"],
                        },
                        "active_rule": summary["active_rule"],
                        "live_check": live_check,
                        "protocol_items": summary["protocol_items"],
                        "attempts": summary["attempts"],
                        "documents": docs,
                        "document_requests": doc_reqs,
                        "messages": msgs,
                        "rule_checks": checks,
                        "decisions": decisions,
                    },
                )
            return

        if path == "/api/curriculum":
            sess = self._require_auth()
            if not sess:
                return
            with self._db() as db:
                versions = db.fetchall("SELECT * FROM curriculum_versions ORDER BY id DESC")
                vid = qs.get("version_id", [""])[0]
                if vid and vid.isdigit():
                    active_vid = int(vid)
                else:
                    active_v = next((v for v in versions if v["is_active"]), versions[0] if versions else None)
                    active_vid = active_v["id"] if active_v else 0
                courses = db.fetchall(
                    "SELECT * FROM catalog_courses WHERE curriculum_version_id = ? ORDER BY semester ASC, code ASC",
                    (active_vid,),
                )
                protocols = db.fetchall("SELECT * FROM protocol_items ORDER BY protocol_code ASC, sort_order ASC")
            self.send_json(
                200,
                {
                    "versions": versions,
                    "selected_version_id": active_vid,
                    "courses": courses,
                    "protocols": protocols,
                },
            )
            return

        if path == "/api/rules":
            sess = self._require_auth()
            if not sess:
                return
            with self._db() as db:
                rows = db.fetchall("SELECT * FROM rule_versions ORDER BY program_type ASC, version_no DESC")
                for r in rows:
                    r["rules"] = json.loads(r["rules_json"])
            self.send_json(200, {"rule_versions": rows})
            return

        if path == "/api/audit-logs":
            sess = self._require_auth(roles={"coordinator", "chair"})
            if not sess:
                return
            sid_filter = qs.get("student_id", [""])[0].strip()
            action_filter = qs.get("action", [""])[0].strip()
            try:
                limit = max(1, min(500, int(qs.get("limit", ["200"])[0])))
            except ValueError:
                limit = 200

            clauses = []
            params: list[Any] = []
            if sid_filter:
                clauses.append("student_id = ?")
                params.append(sid_filter)
            if action_filter:
                clauses.append("action LIKE ?")
                params.append(f"%{action_filter}%")
            where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            params.append(limit)

            with self._db() as db:
                logs = db.fetchall(f"SELECT * FROM audit_logs {where} ORDER BY id DESC LIMIT ?", params)
                for item in logs:
                    item["old_value"] = json.loads(item["old_value_json"]) if item["old_value_json"] else None
                    item["new_value"] = json.loads(item["new_value_json"]) if item["new_value_json"] else None
            self.send_json(200, {"audit_logs": logs})
            return

        m_doc = re.fullmatch(r"/api/documents/(\d+)/download", path)
        if m_doc:
            sess = self._require_auth()
            if not sess:
                return
            doc_id = int(m_doc.group(1))
            with self._db() as db:
                doc = db.fetchone("SELECT * FROM documents WHERE id = ?", (doc_id,))
                if not doc:
                    self.send_json(404, {"error": "Belge bulunamadı."})
                    return
                if not self._can_access_student(sess, doc["student_id"]):
                    self.send_json(403, {"error": "Bu belgeye erişim yetkiniz bulunmamaktadır."})
                    return
                raw = bytes(doc["content"])
                safe_name = sanitize_filename(doc["original_name"]).encode("ascii", "ignore").decode("ascii") or "belge.pdf"
                self.send_response(200)
                self.send_header("Content-Type", doc["mime_type"])
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
                self.end_headers()
                self.wfile.write(raw)
            return

        self.send_json(404, {"error": "API uç noktası bulunamadı."})

    # ------------------------------------------------------------------
    # POST ROUTES
    # ------------------------------------------------------------------
    def _handle_post(self) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)

        # 1. Giriş (CSRF gerekmez, oran sınırı ve hesap kilidi uygulanır)
        if path == "/api/login":
            data = self._read_json()
            if data is None:
                return
            username = str(data.get("username") or "").strip()
            password = str(data.get("password") or "")
            ip = self._client_ip()

            if not username or not password:
                self.send_json(400, {"error": "Kullanıcı adı ve şifre alanları zorunludur."})
                return

            allowed, wait_sec, lock_msg = rate_limiter.check(username, ip)
            if not allowed:
                self.send_json(429, {"error": lock_msg, "retry_after": wait_sec})
                return

            with self._db() as db:
                user = db.fetchone(
                    "SELECT * FROM users WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)",
                    (username, username),
                )
                if not user or not user["is_active"] or not verify_password(password, user["password_hash"]):
                    locked, rem = rate_limiter.record_failure(username, ip)
                    write_audit_log(
                        db,
                        actor={"username": username, "full_name": "Anonim", "role": "anonymous"},
                        action="BASARISIZ_GIRIS",
                        entity_type="auth",
                        entity_id=username,
                        new_value={"locked": locked, "remaining_attempts": rem},
                        reason="Hatalı kullanıcı adı veya şifre.",
                        ip_address=ip,
                    )
                    if locked:
                        self.send_json(
                            429,
                            {"error": "Çok fazla hatalı giriş yapıldı. Hesap 5 dakika süreyle geçici olarak kilitlendi."},
                        )
                    else:
                        self.send_json(
                            401,
                            {"error": f"Kullanıcı bilgileri hatalı. (Kalan deneme hakkı: {rem})"},
                        )
                    return

                rate_limiter.record_success(username)
                token = secrets.token_urlsafe(32)
                csrf_token = secrets.token_urlsafe(24)
                expires_at = time.time() + SESSION_TTL_SECONDS
                db.execute(
                    """
                    INSERT INTO sessions (token, user_id, csrf_token, expires_at, ip_address, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (token, user["id"], csrf_token, expires_at, ip, now_tr_str()),
                )
                write_audit_log(
                    db,
                    actor=user,
                    action="OTURUM_ACILDI",
                    entity_type="auth",
                    entity_id=user["username"],
                    student_id=user["student_id"],
                    ip_address=ip,
                )

            cookie_val = f"session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_TTL_SECONDS}"
            if self._is_https():
                cookie_val += "; Secure"

            self.send_json(
                200,
                {
                    "success": True,
                    "user": {
                        "username": user["username"],
                        "role": user["role"],
                        "full_name": user["full_name"],
                        "student_id": user["student_id"],
                    },
                    "redirect": _role_home(user["role"]),
                    "csrf_token": csrf_token,
                },
                extra_headers={"Set-Cookie": cookie_val},
            )
            return

        # 2. Çıkış
        if path == "/api/logout":
            sess = self._require_auth(check_csrf=True)
            if not sess:
                return
            with self._db() as db:
                db.execute("DELETE FROM sessions WHERE token = ?", (sess["token"],))
                write_audit_log(
                    db,
                    actor=sess,
                    action="OTURUM_KAPATILDI",
                    entity_type="auth",
                    entity_id=sess["username"],
                    student_id=sess["student_id"],
                    ip_address=self._client_ip(),
                )
            self.send_json(
                200,
                {"success": True},
                extra_headers={"Set-Cookie": "session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"},
            )
            return

        # 3. Belge yükleme (multipart/form-data, sürümleme + güvenlik doğrulaması)
        if path == "/api/documents/upload":
            sess = self._require_auth(roles={"student", "coordinator"}, check_csrf=True)
            if not sess:
                return
            raw = self._read_body(max_bytes=MAX_UPLOAD_BYTES + 256 * 1024)
            if raw is None:
                return
            fields, files = _extract_multipart_form(self.headers.get("Content-Type", ""), raw)
            if "file" not in files:
                self.send_json(400, {"error": "Lütfen yüklenecek belge dosyasını seçiniz."})
                return

            orig_name, content = files["file"]
            ok, err, mime, sha256 = validate_upload(orig_name, content)
            if not ok:
                self.send_json(400, {"error": err})
                return

            student_id = (
                sess["student_id"] if sess["role"] == "student" else str(fields.get("student_id") or "").strip()
            )
            doc_type = str(fields.get("doc_type") or "EK_BELGE").strip().upper()
            term = str(fields.get("term") or "").strip()
            doc_group_id = str(fields.get("doc_group_id") or "").strip()
            review_note = str(fields.get("note") or "").strip()
            request_id_raw = str(fields.get("request_id") or "").strip()
            request_id = int(request_id_raw) if request_id_raw.isdigit() else None

            if not student_id:
                self.send_json(400, {"error": "Öğrenci numarası belirtilmelidir."})
                return

            clean_name = sanitize_filename(orig_name)
            ext = Path(clean_name).suffix.lower()
            allowed_doc_types = {
                "DONEM_SONU_TRANSKRIPT",
                "PROTOKOL_FORMU",
                "FORM01",
                "MUAFİYET_FORMU",
                "EK_BELGE",
                "MESAJ_EKI",
            }
            if doc_type not in allowed_doc_types:
                self.send_json(400, {"error": "Geçersiz belge türü seçildi."})
                return

            stored_name = f"{secrets.token_hex(12)}{ext}"
            ts = now_tr_str()

            with self._db() as db:
                if not db.fetchone("SELECT 1 AS ok FROM students WHERE student_id = ?", (student_id,)):
                    self.send_json(404, {"error": "Öğrenci bulunamadı."})
                    return

                if request_id is not None:
                    req_row = db.fetchone(
                        "SELECT id, student_id, status FROM document_requests WHERE id = ?",
                        (request_id,),
                    )
                    if not req_row or req_row["student_id"] != student_id:
                        self.send_json(403, {"error": "Belirtilen ek belge talebi bu öğrenciye ait değildir."})
                        return
                    if req_row["status"] != "ACIK":
                        self.send_json(409, {"error": "Bu ek belge talebi zaten yanıtlanmış veya kapatılmıştır."})
                        return

                version_no = 1
                old_doc_meta = None
                if doc_group_id:
                    prev = db.fetchone(
                        "SELECT id, student_id, version_no, original_name, status FROM documents WHERE doc_group_id = ? ORDER BY version_no DESC LIMIT 1",
                        (doc_group_id,),
                    )
                    if not prev or prev["student_id"] != student_id:
                        self.send_json(403, {"error": "Belirtilen belge grubu bu öğrenciye ait değildir."})
                        return
                    if sess["role"] == "student" and prev["status"] == "ONAYLI_KILITLI":
                        self.send_json(409, {"error": "Onaylanmış ve kilitlenmiş bir belgenin üzerine öğrenci tarafından yeni sürüm yüklenemez."})
                        return
                    version_no = int(prev["version_no"]) + 1
                    old_doc_meta = {
                        "id": prev["id"],
                        "version_no": prev["version_no"],
                        "original_name": prev["original_name"],
                        "status": prev["status"],
                    }
                    db.execute("UPDATE documents SET is_latest = 0 WHERE doc_group_id = ? AND student_id = ?", (doc_group_id, student_id))
                else:
                    doc_group_id = f"GRP-{student_id}-{secrets.token_hex(4).upper()}"

                initial_status = "ONAYLI_KILITLI" if sess["role"] == "coordinator" and doc_type != "MESAJ_EKI" else "ONAY_BEKLIYOR"
                if doc_type == "MESAJ_EKI":
                    initial_status = "ONAYLI_KILITLI"

                doc_id = db.insert_returning_id(
                    """
                    INSERT INTO documents (
                        doc_group_id, version_no, is_latest, student_id, doc_type, term,
                        original_name, stored_name, mime_type, size_bytes, sha256, content,
                        status, review_note, request_id, uploaded_by, reviewed_by, reviewed_at, created_at
                    ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        doc_group_id,
                        version_no,
                        student_id,
                        doc_type,
                        term,
                        clean_name,
                        stored_name,
                        mime,
                        len(content),
                        sha256,
                        content,
                        initial_status,
                        review_note,
                        request_id,
                        sess["full_name"],
                        sess["full_name"] if initial_status == "ONAYLI_KILITLI" else None,
                        ts if initial_status == "ONAYLI_KILITLI" else None,
                        ts,
                    ),
                )

                if request_id:
                    db.execute(
                        "UPDATE document_requests SET status = 'YANITLANDI', fulfilled_doc_id = ?, updated_at = ? WHERE id = ? AND student_id = ?",
                        (doc_id, ts, request_id, student_id),
                    )

                write_audit_log(
                    db,
                    actor=sess,
                    action="BELGE_YUKLENDI" if version_no == 1 else "BELGE_YENI_SURUM_YUKLENDI",
                    entity_type="document",
                    entity_id=doc_id,
                    student_id=student_id,
                    old_value=old_doc_meta,
                    new_value={
                        "doc_group_id": doc_group_id,
                        "version_no": version_no,
                        "doc_type": doc_type,
                        "original_name": clean_name,
                        "size_bytes": len(content),
                        "sha256": sha256[:16],
                    },
                    reason=review_note or "Belge sisteme yüklendi.",
                    ip_address=self._client_ip(),
                )

            broadcast_event("state_change", {"entity": "document", "student_id": student_id}, target_student_id=student_id)
            self.send_json(
                201,
                {
                    "success": True,
                    "document": {
                        "id": doc_id,
                        "doc_group_id": doc_group_id,
                        "version_no": version_no,
                        "original_name": clean_name,
                        "doc_type": doc_type,
                        "status": initial_status,
                    },
                },
            )
            return

        # 4. Yeni kabul edilmiş öğrenci kaydı (yalnızca koordinatör)
        if path == "/api/students":
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            data = self._read_json()
            if data is None:
                return
            sid = str(data.get("student_id") or "").strip()
            full_name = str(data.get("full_name") or "").strip()
            program_type = str(data.get("program_type") or "CAP").strip().upper()
            major_dept = str(data.get("major_dept") or "").strip()
            admission_term = str(data.get("admission_term") or "2026-2027 Güz").strip()
            email = str(data.get("email") or f"{sid}@ogr.selcuk.edu.tr").strip()
            phone = str(data.get("phone") or "").strip()
            notes = str(data.get("notes") or "").strip()
            password = str(data.get("password") or "").strip()
            try:
                major_gano = float(data.get("major_gano", 3.0))
            except (TypeError, ValueError):
                self.send_json(400, {"error": "Anadal GANO geçerli bir sayı olmalıdır."})
                return

            if not sid or not full_name or not major_dept or program_type not in ("CAP", "YDP"):
                self.send_json(400, {"error": "Öğrenci no, ad soyad, anadal bölümü ve program türü (CAP/YDP) zorunludur."})
                return
            if major_gano < 0 or major_gano > 4.0:
                self.send_json(400, {"error": "GANO 0.00 ile 4.00 arasında olmalıdır."})
                return
            if password:
                ok_pw, err_pw = is_strong_password(password)
                if not ok_pw:
                    self.send_json(400, {"error": f"Öğrenci şifresi yeterince güçlü değil: {err_pw}"})
                    return

            protocol_code = "CAP-EE-BM" if program_type == "CAP" else "YDP-BM"
            ts = now_tr_str()

            with self._db() as db:
                if db.fetchone("SELECT 1 AS ok FROM students WHERE student_id = ?", (sid,)):
                    self.send_json(409, {"error": "Bu öğrenci numarası sistemde zaten kayıtlı."})
                    return
                curr = db.fetchone("SELECT id FROM curriculum_versions WHERE is_active = 1 ORDER BY id DESC LIMIT 1")
                curr_id = curr["id"] if curr else 1
                db.execute(
                    """
                    INSERT INTO students (
                        student_id, full_name, email, phone, program_type,
                        major_faculty, major_dept, target_faculty, target_dept,
                        protocol_code, curriculum_version_id, admission_term,
                        major_gano, status, notes, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'Teknoloji Fakültesi', ?, 'Teknoloji Fakültesi', 'Bilgisayar Mühendisliği',
                              ?, ?, ?, ?, 'AKTIF', ?, ?, ?)
                    """,
                    (sid, full_name, email, phone, program_type, major_dept, protocol_code, curr_id, admission_term, major_gano, notes, ts, ts),
                )
                if password and not db.fetchone("SELECT 1 AS ok FROM users WHERE username = ?", (sid,)):
                    db.execute(
                        """
                        INSERT INTO users (username, password_hash, role, full_name, email, student_id, is_active, created_at)
                        VALUES (?, ?, 'student', ?, ?, ?, 1, ?)
                        """,
                        (sid, hash_password(password), full_name, email, sid, ts),
                    )
                evaluate_rules_for_student(db, sid, term=admission_term, checked_by=sess["full_name"], persist=True)
                write_audit_log(
                    db,
                    actor=sess,
                    action="OGRENCI_KAYDEDILDI",
                    entity_type="student",
                    entity_id=sid,
                    student_id=sid,
                    new_value={"student_id": sid, "full_name": full_name, "program_type": program_type, "major_dept": major_dept, "major_gano": major_gano},
                    reason=notes or "Kabul edilen öğrenci sisteme kaydedildi.",
                    ip_address=self._client_ip(),
                )

            broadcast_event("state_change", {"entity": "student", "student_id": sid})
            self.send_json(201, {"success": True, "student_id": sid})
            return

        # 5. Toplu CSV içe aktarım (öğrenciler veya geriye dönük ders/not kayıtları)
        if path == "/api/import/csv":
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            data = self._read_json()
            if data is None:
                return
            mode = str(data.get("mode") or "students").strip().lower()
            csv_text = str(data.get("csv_text") or "").strip()
            reason = str(data.get("reason") or "CSV toplu aktarım").strip()
            if not csv_text:
                self.send_json(400, {"error": "CSV içeriği boş olamaz."})
                return

            reader = csv.DictReader(io.StringIO(csv_text))
            imported = 0
            skipped = []
            ts = now_tr_str()

            with self._db() as db:
                curr = db.fetchone("SELECT id FROM curriculum_versions WHERE is_active = 1 ORDER BY id DESC LIMIT 1")
                curr_id = curr["id"] if curr else 1

                if mode == "students":
                    for idx, row in enumerate(reader, start=2):
                        sid = str(row.get("student_id") or "").strip()
                        name = str(row.get("full_name") or "").strip()
                        ptype = str(row.get("program_type") or "CAP").strip().upper()
                        major = str(row.get("major_dept") or "Elektrik-Elektronik Mühendisliği").strip()
                        term = str(row.get("admission_term") or "2026-2027 Güz").strip()
                        email = str(row.get("email") or f"{sid}@ogr.selcuk.edu.tr").strip()
                        raw_pass = str(row.get("password") or "").strip()
                        try:
                            gano = float(row.get("major_gano") or 3.0)
                        except ValueError:
                            skipped.append(f"Satır {idx}: Geçersiz GANO")
                            continue
                        if gano < 0 or gano > 4.0:
                            skipped.append(f"Satır {idx}: GANO 0.00 ile 4.00 arasında olmalıdır")
                            continue
                        if not sid or not name or ptype not in ("CAP", "YDP"):
                            skipped.append(f"Satır {idx}: Eksik zorunlu alan")
                            continue
                        if raw_pass:
                            ok_pw, err_pw = is_strong_password(raw_pass)
                            if not ok_pw:
                                skipped.append(f"Satır {idx}: {sid} şifresi zayıf ({err_pw})")
                                continue
                        if db.fetchone("SELECT 1 AS ok FROM students WHERE student_id = ?", (sid,)):
                            skipped.append(f"Satır {idx}: {sid} zaten kayıtlı")
                            continue
                        pcode = "CAP-EE-BM" if ptype == "CAP" else "YDP-BM"
                        db.execute(
                            """
                            INSERT INTO students (
                                student_id, full_name, email, phone, program_type,
                                major_faculty, major_dept, target_faculty, target_dept,
                                protocol_code, curriculum_version_id, admission_term,
                                major_gano, status, notes, created_at, updated_at
                            ) VALUES (?, ?, ?, '', ?, 'Teknoloji Fakültesi', ?, 'Teknoloji Fakültesi', 'Bilgisayar Mühendisliği',
                                      ?, ?, ?, ?, 'AKTIF', ?, ?, ?)
                            """,
                            (sid, name, email, ptype, major, pcode, curr_id, term, gano, reason, ts, ts),
                        )
                        if raw_pass and not db.fetchone("SELECT 1 AS ok FROM users WHERE username = ?", (sid,)):
                            db.execute(
                                """
                                INSERT INTO users (username, password_hash, role, full_name, email, student_id, is_active, created_at)
                                VALUES (?, ?, 'student', ?, ?, ?, 1, ?)
                                """,
                                (sid, hash_password(raw_pass), name, email, sid, ts),
                            )
                        evaluate_rules_for_student(db, sid, term=term, checked_by=sess["full_name"], persist=True)
                        imported += 1

                elif mode == "courses":
                    affected_students: set[str] = set()
                    for idx, row in enumerate(reader, start=2):
                        sid = str(row.get("student_id") or "").strip()
                        code = str(row.get("course_code") or "").strip()
                        cname = str(row.get("course_name") or "").strip()
                        term = str(row.get("term") or "2025-2026 Bahar").strip()
                        grade = str(row.get("letter_grade") or "-").strip().upper()
                        slot_code = str(row.get("slot_code") or code).strip()
                        try:
                            ects = int(row.get("ects") or 4)
                        except ValueError:
                            skipped.append(f"Satır {idx}: Geçersiz AKTS")
                            continue
                        if ects <= 0:
                            skipped.append(f"Satır {idx}: AKTS 0'dan büyük olmalıdır")
                            continue
                        if grade not in ("-", "MUAF") and grade not in LETTER_GRADE_POINTS:
                            skipped.append(f"Satır {idx}: Geçersiz harf notu ({grade})")
                            continue
                        if not sid or not code or not cname:
                            skipped.append(f"Satır {idx}: Eksik öğrenci/ders bilgisi")
                            continue
                        if not db.fetchone("SELECT 1 AS ok FROM students WHERE student_id = ?", (sid,)):
                            skipped.append(f"Satır {idx}: {sid} sistemde bulunamadı")
                            continue
                        prev_cnt = db.fetchone(
                            "SELECT COUNT(*) AS c FROM student_course_attempts WHERE student_id = ? AND course_code = ? AND status != 'IPTAL_EDILDI'",
                            (sid, code),
                        )["c"]
                        gp = grade_to_point(grade)
                        is_ex = 1 if grade == "MUAF" else 0
                        db.execute(
                            """
                            INSERT INTO student_course_attempts (
                                student_id, protocol_item_id, slot_code, course_code, course_name,
                                ects, term, attempt_no, letter_grade, grade_point, is_exemption,
                                exemption_footnote, status, transcript_doc_id, reason,
                                submitted_by, reviewed_by, reviewed_at, created_at, updated_at
                            ) VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 'ONAYLI_KILITLI', NULL, ?, ?, ?, ?, ?, ?)
                            """,
                            (sid, slot_code, code, cname, ects, term, prev_cnt + 1, grade, gp, is_ex, reason, sess["username"], sess["full_name"], ts, ts, ts),
                        )
                        affected_students.add(sid)
                        imported += 1
                    for affected_sid in affected_students:
                        evaluate_rules_for_student(db, affected_sid, term="CSV Toplu Aktarım", checked_by=sess["full_name"], persist=True)
                else:
                    self.send_json(400, {"error": "Geçersiz aktarım modu (students veya courses olmalı)."})
                    return

                write_audit_log(
                    db,
                    actor=sess,
                    action="CSV_TOPLU_AKTARIM",
                    entity_type="csv_import",
                    entity_id=mode,
                    new_value={"mode": mode, "imported": imported, "skipped_count": len(skipped)},
                    reason=reason,
                    ip_address=self._client_ip(),
                )

            broadcast_event("state_change", {"entity": "csv_import"})
            self.send_json(200, {"success": True, "imported": imported, "skipped": skipped})
            return

        # 6. Öğrenciye ders/not denemesi ekleme (Öğrenci kendi için, Koordinatör gerekçeli/geriye dönük/muafiyet)
        m_sc = re.fullmatch(r"/api/students/([A-Za-z0-9_-]+)/courses", path)
        if m_sc:
            sess = self._require_auth(roles={"student", "coordinator"}, check_csrf=True)
            if not sess:
                return
            sid = m_sc.group(1)
            if not self._can_access_student(sess, sid):
                self.send_json(403, {"error": "Başka bir öğrencinin ders kaydına işlem yapamazsınız."})
                return
            data = self._read_json()
            if data is None:
                return

            course_code = str(data.get("course_code") or "").strip()
            course_name = str(data.get("course_name") or "").strip()
            slot_code = str(data.get("slot_code") or course_code).strip()
            term = str(data.get("term") or "2026-2027 Güz").strip()
            letter_grade = str(data.get("letter_grade") or "-").strip().upper()
            reason = str(data.get("reason") or "").strip()
            is_exemption = bool(data.get("is_exemption", False))
            footnote_no = data.get("exemption_footnote")
            transcript_doc_id = data.get("transcript_doc_id")
            retroactive_lock = bool(data.get("retroactive_lock", False))
            try:
                ects = int(data.get("ects") or 4)
                parsed_footnote = int(footnote_no) if footnote_no not in (None, "") else None
                parsed_transcript_id = int(transcript_doc_id) if transcript_doc_id not in (None, "") else None
            except (TypeError, ValueError):
                self.send_json(400, {"error": "AKTS, dipnot numarası ve belge kimliği geçerli tam sayı olmalıdır."})
                return

            if ects <= 0:
                self.send_json(400, {"error": "AKTS değeri 0'dan büyük olmalıdır."})
                return

            if not course_code or not course_name:
                self.send_json(400, {"error": "Ders kodu ve ders adı zorunludur."})
                return

            if letter_grade not in ("-", "MUAF") and letter_grade not in LETTER_GRADE_POINTS:
                self.send_json(400, {"error": "Geçersiz harf notu seçimi."})
                return

            # Öğrenci güvenlik kısıtları: kendi kendine muafiyet/kilit veremez; not bildirirken transkript zorunlu!
            if sess["role"] == "student":
                is_exemption = False
                retroactive_lock = False
                parsed_footnote = None
                if letter_grade == "MUAF":
                    self.send_json(403, {"error": "Muafiyet onayı yalnızca koordinatör tarafından tanımlanabilir."})
                    return
                if letter_grade != "-":
                    if not parsed_transcript_id:
                        self.send_json(
                            400,
                            {"error": "Dönem sonu harf notu bildirebilmek için resmi transkript belgesi yüklemeniz zorunludur."},
                        )
                        return
            else:
                if not reason:
                    self.send_json(400, {"error": "Koordinatör tarafından yapılan ders/muafiyet/geriye dönük girişlerde gerekçe zorunludur."})
                    return

            ts = now_tr_str()
            with self._db() as db:
                if not db.fetchone("SELECT 1 AS ok FROM students WHERE student_id = ?", (sid,)):
                    self.send_json(404, {"error": "Öğrenci bulunamadı."})
                    return
                if parsed_transcript_id:
                    doc = db.fetchone(
                        "SELECT id, student_id, doc_type, status FROM documents WHERE id = ?",
                        (parsed_transcript_id,),
                    )
                    if not doc or doc["student_id"] != sid:
                        self.send_json(403, {"error": "Seçilen transkript belgesi bu öğrenciye ait değildir."})
                        return
                    if doc["doc_type"] != "DONEM_SONU_TRANSKRIPT":
                        self.send_json(400, {"error": "Harf notu bildirimi için yalnızca 'Dönem Sonu Transkripti' türündeki belgeler seçilebilir."})
                        return
                    if doc["status"] in ("REDDEDILDI", "IPTAL_EDILDI"):
                        self.send_json(400, {"error": "Reddedilmiş veya iptal edilmiş bir transkript belgesi kullanılamaz."})
                        return

                proto = db.fetchone(
                    "SELECT id FROM protocol_items WHERE slot_code = ? OR course_code = ? LIMIT 1",
                    (slot_code, course_code),
                )
                prev_cnt = db.fetchone(
                    "SELECT COUNT(*) AS c FROM student_course_attempts WHERE student_id = ? AND course_code = ? AND status != 'IPTAL_EDILDI'",
                    (sid, course_code),
                )["c"]
                attempt_no = int(prev_cnt) + 1

                if is_exemption:
                    letter_grade = "MUAF"
                gp = grade_to_point(letter_grade)
                status = "ONAYLI_KILITLI" if (sess["role"] == "coordinator" and (retroactive_lock or is_exemption)) else "ONAY_BEKLIYOR"

                att_id = db.insert_returning_id(
                    """
                    INSERT INTO student_course_attempts (
                        student_id, protocol_item_id, slot_code, course_code, course_name,
                        ects, term, attempt_no, letter_grade, grade_point, is_exemption,
                        exemption_footnote, status, transcript_doc_id, reason,
                        submitted_by, reviewed_by, reviewed_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sid,
                        proto["id"] if proto else None,
                        slot_code,
                        course_code,
                        course_name,
                        ects,
                        term,
                        attempt_no,
                        letter_grade,
                        gp,
                        1 if is_exemption else 0,
                        parsed_footnote,
                        status,
                        parsed_transcript_id,
                        reason,
                        sess["username"],
                        sess["full_name"] if status == "ONAYLI_KILITLI" else None,
                        ts if status == "ONAYLI_KILITLI" else None,
                        ts,
                        ts,
                    ),
                )

                write_audit_log(
                    db,
                    actor=sess,
                    action="DERS_DENEMESI_EKLENDI",
                    entity_type="student_course_attempt",
                    entity_id=att_id,
                    student_id=sid,
                    new_value={
                        "course_code": course_code,
                        "slot_code": slot_code,
                        "term": term,
                        "attempt_no": attempt_no,
                        "letter_grade": letter_grade,
                        "status": status,
                        "is_exemption": is_exemption,
                    },
                    reason=reason or "Yeni ders/not bildirimi oluşturuldu.",
                    ip_address=self._client_ip(),
                )

            broadcast_event("state_change", {"entity": "course", "student_id": sid}, target_student_id=sid)
            self.send_json(201, {"success": True, "id": att_id, "attempt_no": attempt_no, "status": status})
            return

        # 7. Yeni sürümlü yönerge kuralı oluşturma (yalnızca koordinatör; geçmiş kontroller korunur!)
        if path == "/api/rules":
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            data = self._read_json()
            if data is None:
                return
            program_type = str(data.get("program_type") or "").strip().upper()
            title = str(data.get("title") or "").strip()
            effective_date = str(data.get("effective_date") or today_tr_str()).strip()
            senate_ref = str(data.get("senate_ref") or "").strip()
            article_ref = str(data.get("article_ref") or "").strip()
            change_reason = str(data.get("change_reason") or "").strip()
            rules = data.get("rules")

            if program_type not in ("CAP", "YDP") or not title or not article_ref or not change_reason or not isinstance(rules, dict):
                self.send_json(400, {"error": "Program türü, başlık, yönerge maddesi, değişiklik gerekçesi ve sayısal kurallar zorunludur."})
                return

            cleaned_rules: dict[str, Any] = {}
            for rk, rv in rules.items():
                if isinstance(rv, bool):
                    cleaned_rules[rk] = rv
                elif isinstance(rv, (int, float)) and rv >= 0:
                    if "gano" in rk and rv > 4.0:
                        self.send_json(400, {"error": "GANO kural eşikleri 0.00 ile 4.00 arasında olmalıdır."})
                        return
                    cleaned_rules[rk] = rv
                else:
                    self.send_json(400, {"error": "Sayısal yönerge kuralları geçerli ve negatif olmayan değerler olmalıdır."})
                    return
            rules = cleaned_rules

            ts = now_tr_str()
            with self._db() as db:
                prev = db.fetchone(
                    "SELECT * FROM rule_versions WHERE program_type = ? ORDER BY version_no DESC LIMIT 1",
                    (program_type,),
                )
                next_ver = (int(prev["version_no"]) + 1) if prev else 1
                old_rules = json.loads(prev["rules_json"]) if prev else None
                db.execute("UPDATE rule_versions SET is_active = 0 WHERE program_type = ?", (program_type,))
                rv_id = db.insert_returning_id(
                    """
                    INSERT INTO rule_versions (
                        program_type, version_no, title, effective_date, senate_ref,
                        article_ref, rules_json, change_reason, is_active, created_by, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        program_type,
                        next_ver,
                        title,
                        effective_date,
                        senate_ref,
                        article_ref,
                        json.dumps(rules, ensure_ascii=False),
                        change_reason,
                        sess["full_name"],
                        ts,
                    ),
                )
                write_audit_log(
                    db,
                    actor=sess,
                    action="YONERGE_SURUMU_GUNCELLENDI",
                    entity_type="rule_version",
                    entity_id=rv_id,
                    old_value={"version_no": prev["version_no"], "rules": old_rules} if prev else None,
                    new_value={"version_no": next_ver, "article_ref": article_ref, "rules": rules},
                    reason=change_reason,
                    ip_address=self._client_ip(),
                )

            broadcast_event("state_change", {"entity": "rules", "program_type": program_type})
            self.send_json(201, {"success": True, "id": rv_id, "version_no": next_ver})
            return

        # 8. Öğrenci için yeni yönerge kontrolü çalıştırma (eski kontrolleri ezmeden yeni kayıt ekler)
        m_rc = re.fullmatch(r"/api/students/([A-Za-z0-9_-]+)/rule-check", path)
        if m_rc:
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            sid = m_rc.group(1)
            data = self._read_json()
            if data is None:
                return
            term = str(data.get("term") or "2026-2027 Güz").strip()
            with self._db() as db:
                if not db.fetchone("SELECT 1 AS ok FROM students WHERE student_id = ?", (sid,)):
                    self.send_json(404, {"error": "Öğrenci bulunamadı."})
                    return
                chk = evaluate_rules_for_student(db, sid, term=term, checked_by=sess["full_name"], persist=True)
                write_audit_log(
                    db,
                    actor=sess,
                    action="YONERGE_KONTROLU_CALISTIRILDI",
                    entity_type="rule_check",
                    entity_id=chk["id"],
                    student_id=sid,
                    new_value={
                        "term": term,
                        "rule_version_no": chk["rule_version_snapshot"]["version_no"],
                        "overall_status": chk["overall_status"],
                        "warnings_count": len(chk["warnings"]),
                    },
                    reason=f"Aktif sürüm v{chk['rule_version_snapshot']['version_no']} ile değerlendirildi.",
                    ip_address=self._client_ip(),
                )
            broadcast_event("state_change", {"entity": "rule_check", "student_id": sid}, target_student_id=sid)
            self.send_json(201, {"success": True, "rule_check": chk})
            return

        # 9. Ek belge isteği oluşturma (yalnızca koordinatör)
        if path == "/api/document-requests":
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            data = self._read_json()
            if data is None:
                return
            sid = str(data.get("student_id") or "").strip()
            doc_type = str(data.get("doc_type") or "EK_BELGE").strip().upper()
            title = str(data.get("title") or "").strip()
            desc = str(data.get("description") or "").strip()
            due_date = str(data.get("due_date") or "").strip()
            if not sid or not title:
                self.send_json(400, {"error": "Öğrenci numarası ve istenen belge başlığı zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                if not db.fetchone("SELECT 1 AS ok FROM students WHERE student_id = ?", (sid,)):
                    self.send_json(404, {"error": "Öğrenci bulunamadı."})
                    return
                req_id = db.insert_returning_id(
                    """
                    INSERT INTO document_requests (
                        student_id, doc_type, title, description, due_date, status,
                        requested_by, fulfilled_doc_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'ACIK', ?, NULL, ?, ?)
                    """,
                    (sid, doc_type, title, desc, due_date, sess["full_name"], ts, ts),
                )
                write_audit_log(
                    db,
                    actor=sess,
                    action="EK_BELGE_TALEP_EDILDI",
                    entity_type="document_request",
                    entity_id=req_id,
                    student_id=sid,
                    new_value={"doc_type": doc_type, "title": title, "due_date": due_date},
                    reason=desc or title,
                    ip_address=self._client_ip(),
                )
            broadcast_event("state_change", {"entity": "document_request", "student_id": sid}, target_student_id=sid)
            self.send_json(201, {"success": True, "id": req_id})
            return

        # 10. Kalıcı mesajlaşma (ekli destek, bölüm başkanı salt-okunur olduğu için yazamaz!)
        m_msg = re.fullmatch(r"/api/students/([A-Za-z0-9_-]+)/messages", path)
        if m_msg:
            sess = self._require_auth(roles={"student", "coordinator"}, check_csrf=True)
            if not sess:
                return
            sid = m_msg.group(1)
            if not self._can_access_student(sess, sid):
                self.send_json(403, {"error": "Başka bir öğrencinin yazışmasına mesaj gönderemezsiniz."})
                return
            data = self._read_json()
            if data is None:
                return
            body = str(data.get("body") or "").strip()
            att_id = data.get("attachment_doc_id")
            try:
                parsed_att_id = int(att_id) if att_id not in (None, "") else None
            except (TypeError, ValueError):
                self.send_json(400, {"error": "Geçersiz ek belge kimliği."})
                return
            if not body and not parsed_att_id:
                self.send_json(400, {"error": "Mesaj metni veya ek dosya zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                if not db.fetchone("SELECT 1 AS ok FROM students WHERE student_id = ?", (sid,)):
                    self.send_json(404, {"error": "Öğrenci bulunamadı."})
                    return
                if parsed_att_id:
                    doc = db.fetchone("SELECT id, student_id FROM documents WHERE id = ?", (parsed_att_id,))
                    if not doc or doc["student_id"] != sid:
                        self.send_json(400, {"error": "Seçilen ek belge geçersiz veya bu öğrenciye ait değil."})
                        return
                msg_id = db.insert_returning_id(
                    """
                    INSERT INTO messages (
                        student_id, sender_id, sender_name, sender_role, body,
                        attachment_doc_id, is_read_by_student, is_read_by_coordinator, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sid,
                        sess["username"],
                        sess["full_name"],
                        sess["role"],
                        body or "(Belge eki gönderildi)",
                        parsed_att_id,
                        1 if sess["role"] == "student" else 0,
                        1 if sess["role"] == "coordinator" else 0,
                        ts,
                    ),
                )
                write_audit_log(
                    db,
                    actor=sess,
                    action="MESAJ_GONDERILDI",
                    entity_type="message",
                    entity_id=msg_id,
                    student_id=sid,
                    new_value={"body_preview": body[:80], "attachment_doc_id": att_id},
                    ip_address=self._client_ip(),
                )
            broadcast_event(
                "new_message",
                {"student_id": sid, "sender_role": sess["role"], "sender_name": sess["full_name"], "preview": body[:60]},
                target_student_id=sid,
            )
            self.send_json(201, {"success": True, "id": msg_id})
            return

        # 11. Mesajları okundu işaretle
        m_mread = re.fullmatch(r"/api/students/([A-Za-z0-9_-]+)/messages/read", path)
        if m_mread:
            sess = self._require_auth(roles={"student", "coordinator"}, check_csrf=True)
            if not sess:
                return
            sid = m_mread.group(1)
            if not self._can_access_student(sess, sid):
                self.send_json(403, {"error": "Bu işlem için yetkiniz bulunmamaktadır."})
                return
            with self._db() as db:
                if sess["role"] == "student":
                    db.execute("UPDATE messages SET is_read_by_student = 1 WHERE student_id = ?", (sid,))
                else:
                    db.execute("UPDATE messages SET is_read_by_coordinator = 1 WHERE student_id = ?", (sid,))
            self.send_json(200, {"success": True})
            return

        # 12. Karar kaydetme (Mezuniyet, Yan Dal Sertifikası, Kayıt Silme, Dondurma, Ayrılma) - Yalnızca koordinatör
        m_dec = re.fullmatch(r"/api/students/([A-Za-z0-9_-]+)/decisions", path)
        if m_dec:
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            sid = m_dec.group(1)
            data = self._read_json()
            if data is None:
                return
            dec_type = str(data.get("decision_type") or "").strip().upper()
            dec_no = str(data.get("decision_no") or f"KR-{today_tr_str().replace('.', '')}-{secrets.token_hex(2).upper()}").strip()
            reason = str(data.get("reason") or "").strip()
            valid_types = {
                "MEZUNIYET": "MEZUN",
                "YANDAL_SERTIFIKASI": "SERTIFIKA_ALDI",
                "KAYIT_SILME": "KAYDI_SILINDI",
                "KAYIT_DONDURMA": "DONDURULDU",
                "AYRILMA": "AYRILDI",
            }
            if dec_type not in valid_types or not reason:
                self.send_json(400, {"error": "Geçerli bir karar türü ve karar gerekçesi zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                st = db.fetchone("SELECT * FROM students WHERE student_id = ?", (sid,))
                if not st:
                    self.send_json(404, {"error": "Öğrenci bulunamadı."})
                    return
                if st["program_type"] == "YDP" and dec_type == "MEZUNIYET":
                    self.send_json(
                        400,
                        {"error": "Yan Dal (YDP) öğrencisi için ÇAP Mezuniyet Diploması kararı verilemez; Yan Dal Sertifikası seçiniz (Madde 7-(10))."},
                    )
                    return
                if st["program_type"] == "CAP" and dec_type == "YANDAL_SERTIFIKASI":
                    self.send_json(
                        400,
                        {"error": "ÇAP öğrencisi için Yan Dal Sertifikası kararı verilemez; ÇAP Mezuniyet kararı seçiniz."},
                    )
                    return
                if st["status"] in ("MEZUN", "SERTIFIKA_ALDI", "KAYDI_SILINDI", "AYRILDI"):
                    self.send_json(
                        409,
                        {"error": "Öğrenci için zaten aktif bir nihai karar bulunmaktadır. Yeni karar için önce mevcut kararı gerekçeli iptal ediniz."},
                    )
                    return
                last_chk = db.fetchone("SELECT id FROM rule_checks WHERE student_id = ? ORDER BY id DESC LIMIT 1", (sid,))
                dec_id = db.insert_returning_id(
                    """
                    INSERT INTO decisions (
                        student_id, decision_type, decision_no, decision_date,
                        rule_check_id, reason, status, decided_by, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'ONAYLANDI', ?, ?)
                    """,
                    (sid, dec_type, dec_no, today_tr_str(), last_chk["id"] if last_chk else None, reason, sess["full_name"], ts),
                )
                new_status = valid_types[dec_type]
                db.execute("UPDATE students SET status = ?, updated_at = ? WHERE student_id = ?", (new_status, ts, sid))
                write_audit_log(
                    db,
                    actor=sess,
                    action=f"KARAR_KAYDEDILDI_{dec_type}",
                    entity_type="decision",
                    entity_id=dec_id,
                    student_id=sid,
                    old_value={"student_status": st["status"]},
                    new_value={"decision_type": dec_type, "decision_no": dec_no, "student_status": new_status},
                    reason=reason,
                    ip_address=self._client_ip(),
                )
            broadcast_event("state_change", {"entity": "decision", "student_id": sid}, target_student_id=sid)
            self.send_json(201, {"success": True, "id": dec_id, "decision_no": dec_no, "student_status": new_status})
            return

        # 13. Yeni müfredat sürümü oluşturma (klonlayarak)
        if path == "/api/curriculum/versions":
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            data = self._read_json()
            if data is None:
                return
            label = str(data.get("version_label") or "").strip()
            senate_ref = str(data.get("senate_ref") or "").strip()
            notes = str(data.get("notes") or "").strip()
            if not label or not senate_ref:
                self.send_json(400, {"error": "Sürüm adı ve Senato karar referansı zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                prev = db.fetchone("SELECT id FROM curriculum_versions WHERE is_active = 1 ORDER BY id DESC LIMIT 1")
                db.execute("UPDATE curriculum_versions SET is_active = 0")
                new_vid = db.insert_returning_id(
                    """
                    INSERT INTO curriculum_versions (department, version_label, senate_ref, notes, is_active, created_by, created_at)
                    VALUES ('Bilgisayar Mühendisliği', ?, ?, ?, 1, ?, ?)
                    """,
                    (label, senate_ref, notes, sess["full_name"], ts),
                )
                if prev:
                    old_courses = db.fetchall(
                        "SELECT code, name, semester, course_type, theory, lab, credit, ects, is_active FROM catalog_courses WHERE curriculum_version_id = ?",
                        (prev["id"],),
                    )
                    for c in old_courses:
                        db.execute(
                            """
                            INSERT INTO catalog_courses (
                                curriculum_version_id, code, name, semester, course_type,
                                theory, lab, credit, ects, is_active, updated_by, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (new_vid, c["code"], c["name"], c["semester"], c["course_type"], c["theory"], c["lab"], c["credit"], c["ects"], c["is_active"], sess["full_name"], ts),
                        )
                write_audit_log(
                    db,
                    actor=sess,
                    action="MUFREDAT_SURUMU_OLUSTURULDU",
                    entity_type="curriculum_version",
                    entity_id=new_vid,
                    new_value={"version_label": label, "senate_ref": senate_ref},
                    reason=notes or "Yeni müfredat sürümü oluşturuldu.",
                    ip_address=self._client_ip(),
                )
            self.send_json(201, {"success": True, "id": new_vid})
            return

        # 14. Ders kataloğuna ders ekleme
        if path == "/api/curriculum/courses":
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            data = self._read_json()
            if data is None:
                return
            code = str(data.get("code") or "").strip()
            name = str(data.get("name") or "").strip()
            ctype = str(data.get("course_type") or "Teknik Seçmeli").strip()
            reason = str(data.get("reason") or "Katalog güncellemesi").strip()
            try:
                semester = int(data.get("semester") or 5)
                ects = int(data.get("ects") or 4)
                theory = float(data.get("theory") or 3)
                lab = float(data.get("lab") or 0)
                credit = float(data.get("credit") or 3)
            except (TypeError, ValueError):
                self.send_json(400, {"error": "Yarıyıl, kredi ve AKTS sayısal olmalıdır."})
                return
            if not code or not name:
                self.send_json(400, {"error": "Ders kodu ve adı zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                curr = db.fetchone("SELECT id FROM curriculum_versions WHERE is_active = 1 ORDER BY id DESC LIMIT 1")
                vid = int(data.get("curriculum_version_id") or (curr["id"] if curr else 1))
                cid = db.insert_returning_id(
                    """
                    INSERT INTO catalog_courses (
                        curriculum_version_id, code, name, semester, course_type,
                        theory, lab, credit, ects, is_active, updated_by, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (vid, code, name, semester, ctype, theory, lab, credit, ects, sess["full_name"], ts),
                )
                write_audit_log(
                    db,
                    actor=sess,
                    action="KATALOG_DERSI_EKLENDI",
                    entity_type="catalog_course",
                    entity_id=cid,
                    new_value={"code": code, "name": name, "semester": semester, "ects": ects, "course_type": ctype},
                    reason=reason,
                    ip_address=self._client_ip(),
                )
            self.send_json(201, {"success": True, "id": cid})
            return

        self.send_json(404, {"error": "API uç noktası bulunamadı."})

    # ------------------------------------------------------------------
    # PATCH ROUTES
    # ------------------------------------------------------------------
    def _handle_patch(self) -> None:
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)

        # 1. Öğrenci akademik bilgilerini güncelle (yalnızca koordinatör)
        m_st = re.fullmatch(r"/api/students/([A-Za-z0-9_-]+)", path)
        if m_st:
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            sid = m_st.group(1)
            data = self._read_json()
            if data is None:
                return
            reason = str(data.get("reason") or "").strip()
            if not reason:
                self.send_json(400, {"error": "Öğrenci bilgisini güncellemek için gerekçe zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                old = db.fetchone("SELECT * FROM students WHERE student_id = ?", (sid,))
                if not old:
                    self.send_json(404, {"error": "Öğrenci bulunamadı."})
                    return
                try:
                    new_major_gano = float(data.get("major_gano", old["major_gano"]))
                    new_drop = int(data.get("major_gano_drop_count", old["major_gano_drop_count"]))
                    new_no_course = int(data.get("consecutive_no_course_terms", old["consecutive_no_course_terms"]))
                    new_low_minor = int(data.get("consecutive_low_minor_gano_terms", old["consecutive_low_minor_gano_terms"]))
                except (TypeError, ValueError):
                    self.send_json(400, {"error": "GANO ve dönem sayaçları geçerli sayısal değerler olmalıdır."})
                    return
                if new_major_gano < 0 or new_major_gano > 4.0 or new_drop < 0 or new_no_course < 0 or new_low_minor < 0:
                    self.send_json(400, {"error": "GANO 0.00-4.00 arasında, dönem sayaçları 0 veya büyük olmalıdır."})
                    return
                new_grad = 1 if data.get("major_graduated", old["major_graduated"]) else 0
                new_notes = str(data.get("notes", old["notes"])).strip()

                db.execute(
                    """
                    UPDATE students
                    SET major_gano = ?, major_gano_drop_count = ?, consecutive_no_course_terms = ?,
                        consecutive_low_minor_gano_terms = ?, major_graduated = ?, notes = ?, updated_at = ?
                    WHERE student_id = ?
                    """,
                    (new_major_gano, new_drop, new_no_course, new_low_minor, new_grad, new_notes, ts, sid),
                )
                write_audit_log(
                    db,
                    actor=sess,
                    action="OGRENCI_GUNCELLENDI",
                    entity_type="student",
                    entity_id=sid,
                    student_id=sid,
                    old_value={
                        "major_gano": old["major_gano"],
                        "major_gano_drop_count": old["major_gano_drop_count"],
                        "consecutive_no_course_terms": old["consecutive_no_course_terms"],
                        "consecutive_low_minor_gano_terms": old["consecutive_low_minor_gano_terms"],
                        "major_graduated": old["major_graduated"],
                        "notes": old["notes"],
                    },
                    new_value={
                        "major_gano": new_major_gano,
                        "major_gano_drop_count": new_drop,
                        "consecutive_no_course_terms": new_no_course,
                        "consecutive_low_minor_gano_terms": new_low_minor,
                        "major_graduated": new_grad,
                        "notes": new_notes,
                    },
                    reason=reason,
                    ip_address=self._client_ip(),
                )
                chk = evaluate_rules_for_student(
                    db, sid, term=str(data.get("term") or "2026-2027 Güz"), checked_by=sess["full_name"], persist=True
                )
            broadcast_event("state_change", {"entity": "student", "student_id": sid}, target_student_id=sid)
            self.send_json(200, {"success": True, "rule_check": chk})
            return

        # 2. Ders denemesi inceleme: Onayla & Kilitle / Gerekçeli Ret / Düzeltme / İptal (yalnızca koordinatör)
        m_crev = re.fullmatch(r"/api/courses/(\d+)/review", path)
        if m_crev:
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            att_id = int(m_crev.group(1))
            data = self._read_json()
            if data is None:
                return
            action = str(data.get("action") or "").strip().lower()
            reason = str(data.get("reason") or "").strip()
            status_map = {
                "approve": "ONAYLI_KILITLI",
                "reject": "REDDEDILDI",
                "revision": "DUZELTME_ISTENDI",
                "cancel": "IPTAL_EDILDI",
            }
            if action not in status_map:
                self.send_json(400, {"error": "Geçersiz inceleme işlemi."})
                return
            if action in ("reject", "revision", "cancel") and not reason:
                self.send_json(400, {"error": "Ret, düzeltme ve iptal işlemlerinde gerekçe yazılması zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                old = db.fetchone("SELECT * FROM student_course_attempts WHERE id = ?", (att_id,))
                if not old:
                    self.send_json(404, {"error": "Ders kaydı bulunamadı."})
                    return
                if old["status"] == "ONAYLI_KILITLI" and action != "cancel":
                    self.send_json(409, {"error": "Onaylanmış ve kilitlenmiş ders kaydı yalnızca gerekçeli iptal edilebilir."})
                    return
                new_status = status_map[action]
                new_reason = reason or old["reason"] or "Koordinatör tarafından onaylandı ve kilitlendi."
                db.execute(
                    """
                    UPDATE student_course_attempts
                    SET status = ?, reason = ?, reviewed_by = ?, reviewed_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_status, new_reason, sess["full_name"], ts, ts, att_id),
                )
                write_audit_log(
                    db,
                    actor=sess,
                    action=f"DERS_INCELEME_{new_status}",
                    entity_type="student_course_attempt",
                    entity_id=att_id,
                    student_id=old["student_id"],
                    old_value={"status": old["status"], "letter_grade": old["letter_grade"], "course_code": old["course_code"]},
                    new_value={"status": new_status, "letter_grade": old["letter_grade"], "course_code": old["course_code"]},
                    reason=new_reason,
                    ip_address=self._client_ip(),
                )
            broadcast_event("state_change", {"entity": "course", "student_id": old["student_id"]}, target_student_id=old["student_id"])
            self.send_json(200, {"success": True, "status": new_status})
            return

        # 3. Öğrencinin düzeltme istenen ders kaydını güncellemesi (kilitli kayda dokunamaz!)
        m_cres = re.fullmatch(r"/api/courses/(\d+)/resubmit", path)
        if m_cres:
            sess = self._require_auth(roles={"student"}, check_csrf=True)
            if not sess:
                return
            att_id = int(m_cres.group(1))
            data = self._read_json()
            if data is None:
                return
            letter_grade = str(data.get("letter_grade") or "-").strip().upper()
            transcript_doc_id = data.get("transcript_doc_id")
            reason = str(data.get("reason") or "Öğrenci düzeltmesi ile tekrar onaya sunuldu.").strip()
            try:
                parsed_tr_id = int(transcript_doc_id) if transcript_doc_id not in (None, "") else None
            except (TypeError, ValueError):
                self.send_json(400, {"error": "Geçersiz transkript belge kimliği."})
                return
            if letter_grade != "-" and letter_grade not in LETTER_GRADE_POINTS:
                self.send_json(400, {"error": "Geçersiz harf notu."})
                return
            if letter_grade != "-" and not parsed_tr_id:
                self.send_json(400, {"error": "Harf notu bildirimi için transkript belgesi seçilmelidir."})
                return
            ts = now_tr_str()
            with self._db() as db:
                old = db.fetchone("SELECT * FROM student_course_attempts WHERE id = ?", (att_id,))
                if not old or old["student_id"] != sess["student_id"]:
                    self.send_json(403, {"error": "Bu ders kaydı üzerinde işlem yapma yetkiniz yoktur."})
                    return
                if old["status"] not in ("DUZELTME_ISTENDI", "ONAY_BEKLIYOR"):
                    self.send_json(409, {"error": "Onaylı/kilitli veya iptal edilmiş ders kaydı değiştirilemez."})
                    return
                if parsed_tr_id:
                    doc = db.fetchone(
                        "SELECT id, student_id, doc_type, status FROM documents WHERE id = ?",
                        (parsed_tr_id,),
                    )
                    if not doc or doc["student_id"] != sess["student_id"]:
                        self.send_json(403, {"error": "Seçilen transkript belgesi size ait değildir."})
                        return
                    if doc["doc_type"] != "DONEM_SONU_TRANSKRIPT":
                        self.send_json(400, {"error": "Düzeltme bildiriminde yalnızca 'Dönem Sonu Transkripti' türündeki belge kullanılabilir."})
                        return
                    if doc["status"] in ("REDDEDILDI", "IPTAL_EDILDI"):
                        self.send_json(400, {"error": "Reddedilmiş veya iptal edilmiş bir transkript belgesi kullanılamaz."})
                        return
                gp = grade_to_point(letter_grade)
                db.execute(
                    """
                    UPDATE student_course_attempts
                    SET letter_grade = ?, grade_point = ?, transcript_doc_id = ?, status = 'ONAY_BEKLIYOR', reason = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (letter_grade, gp, parsed_tr_id if parsed_tr_id else old["transcript_doc_id"], reason, ts, att_id),
                )
                write_audit_log(
                    db,
                    actor=sess,
                    action="DERS_DUZELTME_GONDERILDI",
                    entity_type="student_course_attempt",
                    entity_id=att_id,
                    student_id=sess["student_id"],
                    old_value={"status": old["status"], "letter_grade": old["letter_grade"]},
                    new_value={"status": "ONAY_BEKLIYOR", "letter_grade": letter_grade},
                    reason=reason,
                    ip_address=self._client_ip(),
                )
            broadcast_event("state_change", {"entity": "course", "student_id": sess["student_id"]}, target_student_id=sess["student_id"])
            self.send_json(200, {"success": True})
            return

        # 4. Belge inceleme (yalnızca koordinatör)
        m_drev = re.fullmatch(r"/api/documents/(\d+)/review", path)
        if m_drev:
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            doc_id = int(m_drev.group(1))
            data = self._read_json()
            if data is None:
                return
            action = str(data.get("action") or "").strip().lower()
            note = str(data.get("note") or "").strip()
            status_map = {"approve": "ONAYLI_KILITLI", "reject": "REDDEDILDI", "revision": "DUZELTME_ISTENDI", "cancel": "IPTAL_EDILDI"}
            if action not in status_map:
                self.send_json(400, {"error": "Geçersiz belge inceleme işlemi."})
                return
            if action in ("reject", "revision", "cancel") and not note:
                self.send_json(400, {"error": "Belge ret, düzeltme veya iptal işleminde gerekçe zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                old = db.fetchone("SELECT id, student_id, status, original_name, request_id FROM documents WHERE id = ?", (doc_id,))
                if not old:
                    self.send_json(404, {"error": "Belge bulunamadı."})
                    return
                if old["status"] == "ONAYLI_KILITLI" and action != "cancel":
                    self.send_json(409, {"error": "Onaylanmış ve kilitlenmiş belge yalnızca gerekçeli iptal edilebilir."})
                    return
                new_status = status_map[action]
                db.execute(
                    "UPDATE documents SET status = ?, review_note = ?, reviewed_by = ?, reviewed_at = ? WHERE id = ?",
                    (new_status, note or "Belge incelendi ve onaylandı.", sess["full_name"], ts, doc_id),
                )
                if old["request_id"] and new_status == "ONAYLI_KILITLI":
                    db.execute(
                        "UPDATE document_requests SET status = 'ONAYLANDI', updated_at = ? WHERE id = ? AND student_id = ?",
                        (ts, old["request_id"], old["student_id"]),
                    )
                write_audit_log(
                    db,
                    actor=sess,
                    action=f"BELGE_{new_status}",
                    entity_type="document",
                    entity_id=doc_id,
                    student_id=old["student_id"],
                    old_value={"status": old["status"], "original_name": old["original_name"]},
                    new_value={"status": new_status, "review_note": note},
                    reason=note or "Belge onaylandı.",
                    ip_address=self._client_ip(),
                )
            broadcast_event("state_change", {"entity": "document", "student_id": old["student_id"]}, target_student_id=old["student_id"])
            self.send_json(200, {"success": True, "status": new_status})
            return

        # 5. Katalog dersi düzenleme / pasife alma (silme yok!)
        m_cat = re.fullmatch(r"/api/curriculum/courses/(\d+)", path)
        if m_cat:
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            cid = int(m_cat.group(1))
            data = self._read_json()
            if data is None:
                return
            reason = str(data.get("reason") or "").strip()
            if not reason:
                self.send_json(400, {"error": "Katalog dersi güncelleme/pasife alma için gerekçe zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                old = db.fetchone("SELECT * FROM catalog_courses WHERE id = ?", (cid,))
                if not old:
                    self.send_json(404, {"error": "Katalog dersi bulunamadı."})
                    return
                new_name = str(data.get("name", old["name"])).strip()
                try:
                    new_sem = int(data.get("semester", old["semester"]))
                    new_ects = int(data.get("ects", old["ects"]))
                    new_theory = float(data.get("theory", old["theory"]))
                    new_lab = float(data.get("lab", old["lab"]))
                    new_credit = float(data.get("credit", old["credit"]))
                except (TypeError, ValueError):
                    self.send_json(400, {"error": "Yarıyıl, teorik, uygulama, kredi ve AKTS değerleri geçerli sayı olmalıdır."})
                    return
                if not new_name or new_ects <= 0 or new_sem < 1 or new_sem > 8 or new_credit < 0 or new_theory < 0 or new_lab < 0:
                    self.send_json(400, {"error": "Ders adı, yarıyıl (1-8), saat, kredi ve AKTS değerleri geçerli olmalıdır."})
                    return
                new_type = str(data.get("course_type", old["course_type"])).strip()
                new_active = 1 if data.get("is_active", old["is_active"]) else 0
                db.execute(
                    """
                    UPDATE catalog_courses
                    SET name = ?, semester = ?, theory = ?, lab = ?, credit = ?, ects = ?, course_type = ?, is_active = ?, updated_by = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_name, new_sem, new_theory, new_lab, new_credit, new_ects, new_type, new_active, sess["full_name"], ts, cid),
                )
                write_audit_log(
                    db,
                    actor=sess,
                    action="KATALOG_DERSI_GUNCELLENDI",
                    entity_type="catalog_course",
                    entity_id=cid,
                    old_value={
                        "name": old["name"],
                        "semester": old["semester"],
                        "ects": old["ects"],
                        "credit": old["credit"],
                        "course_type": old["course_type"],
                        "is_active": old["is_active"],
                    },
                    new_value={
                        "name": new_name,
                        "semester": new_sem,
                        "ects": new_ects,
                        "credit": new_credit,
                        "course_type": new_type,
                        "is_active": new_active,
                    },
                    reason=reason,
                    ip_address=self._client_ip(),
                )
            self.send_json(200, {"success": True})
            return

        # 6. Karar iptali (silinmez, gerekçeli iptal edilir)
        m_dcan = re.fullmatch(r"/api/decisions/(\d+)/cancel", path)
        if m_dcan:
            sess = self._require_auth(roles={"coordinator"}, check_csrf=True)
            if not sess:
                return
            dec_id = int(m_dcan.group(1))
            data = self._read_json()
            if data is None:
                return
            reason = str(data.get("reason") or "").strip()
            if not reason:
                self.send_json(400, {"error": "Karar iptali için gerekçe zorunludur."})
                return
            ts = now_tr_str()
            with self._db() as db:
                old = db.fetchone("SELECT * FROM decisions WHERE id = ?", (dec_id,))
                if not old:
                    self.send_json(404, {"error": "Karar kaydı bulunamadı."})
                    return
                if old["status"] == "IPTAL_EDILDI":
                    self.send_json(409, {"error": "Bu karar zaten iptal edilmiş durumdadır."})
                    return
                db.execute("UPDATE decisions SET status = 'IPTAL_EDILDI' WHERE id = ?", (dec_id,))
                db.execute("UPDATE students SET status = 'AKTIF', updated_at = ? WHERE student_id = ?", (ts, old["student_id"]))
                write_audit_log(
                    db,
                    actor=sess,
                    action="KARAR_IPTAL_EDILDI",
                    entity_type="decision",
                    entity_id=dec_id,
                    student_id=old["student_id"],
                    old_value={"status": old["status"], "decision_type": old["decision_type"]},
                    new_value={"status": "IPTAL_EDILDI", "student_status": "AKTIF"},
                    reason=reason,
                    ip_address=self._client_ip(),
                )
            broadcast_event("state_change", {"entity": "decision", "student_id": old["student_id"]}, target_student_id=old["student_id"])
            self.send_json(200, {"success": True})
            return

        self.send_json(404, {"error": "API uç noktası bulunamadı."})


def create_server(host: str = "0.0.0.0", port: int = 8080, db_path: Path | None = None, database_url: str | None = None) -> ThreadingHTTPServer:
    """Veritabanını hazırlar ve HTTP sunucu örneğini oluşturur."""
    if db_path is None and database_url is None:
        ensure_database_config()
    with get_db(db_path=db_path, database_url=database_url) as db:
        init_schema(db)
        seed_if_empty(db)

    class ConfiguredHandler(AppHandler):
        pass

    ConfiguredHandler.db_path = db_path
    ConfiguredHandler.database_url = database_url
    return ThreadingHTTPServer((host, port), ConfiguredHandler)


def run() -> None:
    port = int(os.getenv("PORT", "8080"))
    server = create_server(host="0.0.0.0", port=port)
    print(f"Selçuk Üniversitesi ÇAP/YDP Takip Otomasyonu çalışıyor: http://localhost:{server.server_port}", flush=True)
    server.serve_forever()
