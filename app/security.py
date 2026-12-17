"""Güvenlik katmanı: PBKDF2 şifre hash, CSRF, oran sınırı/hesap kilidi, dosya içerik denetimi."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any

# Türkiye saati (UTC+3)
TR_TZ = dt.timezone(dt.timedelta(hours=3))

PBKDF2_ITERATIONS = 200_000
SESSION_TTL_SECONDS = 8 * 3600  # 8 saat

# Giriş oran sınırı ve hesap kilidi ayarları
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 300  # 5 dakika
IP_WINDOW_SECONDS = 60
IP_MAX_ATTEMPTS = 30

# Dosya yükleme güvenlik sınırları
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_UPLOAD_EXTENSIONS = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}

# Zararlı içerik imzaları (PDF aktif betik, gömülü çalıştırılabilir, HTML/PHP enjeksiyonu)
PDF_FORBIDDEN_TOKENS = (
    b"/JavaScript",
    b"/JS ",
    b"/JS(",
    b"/JS<",
    b"/Launch",
    b"/OpenAction",
    b"/AA ",
    b"/EmbeddedFile",
    b"/RichMedia",
    b"/XFA",
)
GENERIC_FORBIDDEN_TOKENS = (
    b"<script",
    b"<?php",
    b"javascript:",
    b"onerror=",
    b"onload=",
)


def now_tr_str() -> str:
    """Türkiye saatinde (UTC+3) standart zaman damgası üretir."""
    return dt.datetime.now(TR_TZ).strftime("%d.%m.%Y %H:%M:%S")


def today_tr_str() -> str:
    return dt.datetime.now(TR_TZ).strftime("%d.%m.%Y")


def hash_password(password: str, salt_hex: str | None = None) -> str:
    """PBKDF2-HMAC-SHA256 ile tuzlu şifre özeti üretir."""
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Saklanan PBKDF2 özetini sabit zamanlı (constant-time) doğrular."""
    try:
        scheme, iter_s, salt_hex, hash_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_s)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def is_strong_password(password: str) -> tuple[bool, str]:
    """En az 8 karakter, büyük harf, küçük harf ve rakam zorunluluğunu denetler."""
    if len(password) < 8:
        return False, "Şifre en az 8 karakter olmalıdır."
    if not any(ch.isupper() for ch in password) or not any(ch.islower() for ch in password) or not any(ch.isdigit() for ch in password):
        return False, "Şifre en az bir büyük harf, bir küçük harf ve bir rakam içermelidir."
    return True, ""


def verify_csrf(expected_token: str, provided_token: str) -> bool:
    if not expected_token or not provided_token:
        return False
    return hmac.compare_digest(expected_token, provided_token)


class LoginRateLimiter:
    """Bellek içi giriş oran sınırı ve hesap kilidi yöneticisi."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._account_failures: dict[str, list[float]] = {}
        self._account_locked_until: dict[str, float] = {}
        self._ip_attempts: dict[str, list[float]] = {}

    def check(self, username: str, ip: str) -> tuple[bool, int, str]:
        """(izinli_mi, kalan_saniye, mesaj) döner."""
        now = time.time()
        acct_key = username.lower().strip()
        with self._lock:
            # IP penceresi temizliği
            ip_hist = [t for t in self._ip_attempts.get(ip, []) if now - t < IP_WINDOW_SECONDS]
            self._ip_attempts[ip] = ip_hist
            if len(ip_hist) >= IP_MAX_ATTEMPTS:
                wait = int(IP_WINDOW_SECONDS - (now - ip_hist[0])) + 1
                return False, wait, f"Çok fazla giriş denemesi yapıldı. Lütfen {wait} saniye sonra tekrar deneyiniz."

            # Hesap kilidi kontrolü
            locked_until = self._account_locked_until.get(acct_key, 0.0)
            if locked_until > now:
                wait = int(locked_until - now) + 1
                return False, wait, f"Çok fazla hatalı giriş nedeniyle hesap geçici olarak kilitlendi ({wait} sn kaldı)."

        return True, 0, ""

    def record_failure(self, username: str, ip: str) -> tuple[bool, int]:
        """Hatalı denemeyi kaydeder; (kilitlendi_mi, kalan_deneme) döner."""
        now = time.time()
        acct_key = username.lower().strip()
        with self._lock:
            self._ip_attempts.setdefault(ip, []).append(now)
            hist = [t for t in self._account_failures.get(acct_key, []) if now - t < LOCKOUT_SECONDS]
            hist.append(now)
            self._account_failures[acct_key] = hist
            if len(hist) >= MAX_FAILED_ATTEMPTS:
                self._account_locked_until[acct_key] = now + LOCKOUT_SECONDS
                self._account_failures[acct_key] = []
                return True, 0
            return False, MAX_FAILED_ATTEMPTS - len(hist)

    def record_success(self, username: str) -> None:
        acct_key = username.lower().strip()
        with self._lock:
            self._account_failures.pop(acct_key, None)
            self._account_locked_until.pop(acct_key, None)

    def reset(self) -> None:
        with self._lock:
            self._account_failures.clear()
            self._account_locked_until.clear()
            self._ip_attempts.clear()


def sanitize_filename(filename: str) -> str:
    """Dosya adını yol geçişi (path traversal) ve kontrol karakterlerinden arındırır."""
    base = Path(filename or "belge").name
    cleaned = "".join(ch for ch in base if ch.isalnum() or ch in ("-", "_", ".", " "))
    cleaned = cleaned.strip().strip(".")
    return cleaned or "belge.pdf"


def validate_upload(filename: str, content: bytes) -> tuple[bool, str, str, str]:
    """
    Yüklenen dosyayı uzantı, boyut, magic-byte imzası ve zararlı içerik açısından denetler.
    Dönüş: (gecerli_mi, hata_mesaji, mime_type, sha256)
    """
    if not content:
        return False, "Yüklenen dosya boş olamaz.", "", ""

    if len(content) > MAX_UPLOAD_BYTES:
        return False, "Dosya boyutu en fazla 5 MB olabilir.", "", ""

    clean_name = sanitize_filename(filename)
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        return False, "Yalnızca PDF, PNG ve JPG/JPEG dosyaları kabul edilmektedir.", "", ""

    mime = ALLOWED_UPLOAD_EXTENSIONS[ext]

    # Magic-byte (gerçek dosya başlığı) doğrulaması
    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            return False, "Dosya içeriği geçerli bir PDF belgesi değil (imza uyuşmuyor).", "", ""
        if b"%%EOF" not in content[-2048:]:
            return False, "PDF dosyası bozuk veya eksik görünüyor.", "", ""
        for token in PDF_FORBIDDEN_TOKENS:
            if token in content:
                return (
                    False,
                    "Güvenlik denetimi: PDF belgesi izin verilmeyen aktif betik veya gömülü nesne içeriyor.",
                    "",
                    "",
                )
    elif ext == ".png":
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            return False, "Dosya içeriği geçerli bir PNG görseli değil.", "", ""
    elif ext in (".jpg", ".jpeg"):
        if not content.startswith(b"\xff\xd8\xff"):
            return False, "Dosya içeriği geçerli bir JPEG görseli değil.", "", ""

    # Genel zararlı betik taraması (özellikle poliglot dosya saldırılarına karşı)
    lower_sample = content.lower()
    for token in GENERIC_FORBIDDEN_TOKENS:
        if token in lower_sample:
            return (
                False,
                "Güvenlik denetimi: Dosya içerisinde zararlı betik içeriği tespit edildi.",
                "",
                "",
            )

    digest = hashlib.sha256(content).hexdigest()
    return True, "", mime, digest


def write_audit_log(
    db: Any,
    *,
    actor: dict[str, Any],
    action: str,
    entity_type: str,
    entity_id: Any,
    student_id: str | None = None,
    old_value: Any = None,
    new_value: Any = None,
    reason: str = "",
    ip_address: str = "",
) -> None:
    """Değiştirilemez (append-only) işlem geçmişi kaydı ekler."""
    db.execute(
        """
        INSERT INTO audit_logs (
            created_at, actor_id, actor_name, actor_role, action,
            entity_type, entity_id, student_id, old_value_json,
            new_value_json, reason, ip_address
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            now_tr_str(),
            str(actor.get("username") or actor.get("id") or "sistem"),
            str(actor.get("full_name") or "Sistem"),
            str(actor.get("role") or "system"),
            action,
            entity_type,
            str(entity_id),
            student_id,
            json.dumps(old_value, ensure_ascii=False) if old_value is not None else None,
            json.dumps(new_value, ensure_ascii=False) if new_value is not None else None,
            reason.strip(),
            ip_address,
        ),
    )
