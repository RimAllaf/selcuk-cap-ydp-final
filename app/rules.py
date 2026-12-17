"""Sürümlü yönerge kural motoru ve akademik özet hesaplayıcı."""

from __future__ import annotations

import json
from typing import Any

from app.security import now_tr_str

LETTER_GRADE_POINTS: dict[str, float] = {
    "AA": 4.00,
    "BA": 3.50,
    "BB": 3.00,
    "CB": 2.50,
    "CC": 2.00,
    "DC": 1.50,
    "DD": 1.00,
    "FD": 0.50,
    "FF": 0.00,
}

PASSING_GRADES = {"AA", "BA", "BB", "CB", "CC", "DC", "DD", "MUAF"}
FAILING_GRADES = {"FD", "FF"}


def grade_to_point(letter: str) -> float | None:
    return LETTER_GRADE_POINTS.get((letter or "").strip().upper())


def get_active_rule_version(db: Any, program_type: str) -> dict[str, Any]:
    row = db.fetchone(
        """
        SELECT * FROM rule_versions
        WHERE program_type = ? AND is_active = 1
        ORDER BY version_no DESC LIMIT 1
        """,
        (program_type,),
    )
    if not row:
        raise ValueError(f"{program_type} için aktif yönerge sürümü bulunamadı.")
    row["rules"] = json.loads(row["rules_json"])
    return row


def compute_student_academic_summary(db: Any, student_id: str) -> dict[str, Any]:
    """Öğrencinin onaylı/kilitli dersleri üzerinden AKTS, kalan ders ve program GANO özetini hesaplar."""
    student = db.fetchone("SELECT * FROM students WHERE student_id = ?", (student_id,))
    if not student:
        raise ValueError("Öğrenci bulunamadı.")

    protocol_items = db.fetchall(
        "SELECT * FROM protocol_items WHERE protocol_code = ? ORDER BY sort_order ASC, id ASC",
        (student["protocol_code"],),
    )
    attempts = db.fetchall(
        "SELECT * FROM student_course_attempts WHERE student_id = ? ORDER BY id ASC",
        (student_id,),
    )

    # Onaylı ve kilitli derslerden tamamlananlar (geçer not veya muaf)
    approved_attempts = [a for a in attempts if a["status"] == "ONAYLI_KILITLI"]
    pending_attempts = [a for a in attempts if a["status"] == "ONAY_BEKLIYOR"]

    # Her ders/yuva için son onaylı başarı durumu
    completed_by_key: dict[str, dict[str, Any]] = {}
    gpa_weighted_sum = 0.0
    gpa_ects_sum = 0
    latest_graded_by_code: dict[str, dict[str, Any]] = {}

    for att in approved_attempts:
        key = att["slot_code"] or att["course_code"]
        letter = (att["letter_grade"] or "-").upper()
        if letter in PASSING_GRADES or att["is_exemption"]:
            completed_by_key[key] = att
        if letter in LETTER_GRADE_POINTS:
            latest_graded_by_code[att["course_code"]] = att

    for att in latest_graded_by_code.values():
        pt = LETTER_GRADE_POINTS.get((att["letter_grade"] or "").upper())
        if pt is not None:
            gpa_weighted_sum += pt * int(att["ects"])
            gpa_ects_sum += int(att["ects"])

    program_gano = round(gpa_weighted_sum / gpa_ects_sum, 2) if gpa_ects_sum > 0 else 0.0
    completed_ects = sum(int(a["ects"]) for a in completed_by_key.values())
    completed_courses = len(completed_by_key)

    # Protokol hedefi (ÇAP için protokol toplamı, YDP için aktif kuralın asgari AKTS/dersi)
    active_rule = get_active_rule_version(db, student["program_type"])
    rules = active_rule["rules"]

    if student["program_type"] == "CAP":
        required_ects = int(rules.get("protocol_total_ects", sum(int(p["ects"]) for p in protocol_items) or 135))
        required_courses = len(protocol_items) if protocol_items else 28
    else:
        required_ects = int(rules.get("min_ects", 30))
        required_courses = int(rules.get("min_courses", 6))

    remaining_ects = max(0, required_ects - completed_ects)
    remaining_courses = max(0, required_courses - completed_courses)
    progress_pct = min(100, round((completed_ects / required_ects) * 100)) if required_ects > 0 else 0

    return {
        "student": student,
        "active_rule": active_rule,
        "protocol_items": protocol_items,
        "attempts": attempts,
        "completed_keys": list(completed_by_key.keys()),
        "completed_ects": completed_ects,
        "required_ects": required_ects,
        "remaining_ects": remaining_ects,
        "completed_courses": completed_courses,
        "required_courses": required_courses,
        "remaining_courses": remaining_courses,
        "progress_pct": progress_pct,
        "program_gano": program_gano,
        "pending_count": len(pending_attempts),
    }


def evaluate_rules_for_student(
    db: Any,
    student_id: str,
    *,
    term: str,
    checked_by: str,
    persist: bool = True,
) -> dict[str, Any]:
    """
    Öğrenciyi aktif yönerge sürümüne göre değerlendirir.
    persist=True ise geçmişi değiştirilemez biçimde rule_checks tablosuna kural anlık görüntüsüyle kaydeder.
    """
    summary = compute_student_academic_summary(db, student_id)
    student = summary["student"]
    active_rule = summary["active_rule"]
    rules = active_rule["rules"]
    program_type = student["program_type"]

    major_gano = float(student["major_gano"])
    program_gano = float(summary["program_gano"])
    completed_ects = int(summary["completed_ects"])
    completed_courses = int(summary["completed_courses"])
    required_ects = int(summary["required_ects"])
    no_course_terms = int(student["consecutive_no_course_terms"])
    drop_count = int(student["major_gano_drop_count"])
    major_graduated = bool(student["major_graduated"])

    warnings: list[dict[str, str]] = []

    if program_type == "CAP":
        grad_min = float(rules.get("grad_min_major_gano", 2.72))
        single_drop = float(rules.get("single_drop_major_gano", 2.50))
        second_drop = float(rules.get("second_drop_major_gano", 2.72))
        max_no_course = int(rules.get("max_consecutive_no_course_terms", 2))

        if student["status"] != "DONDURULDU" and no_course_terms >= max_no_course:
            warnings.append(
                {
                    "level": "KRITIK",
                    "code": "CAP_IKI_DONEM_DERS_ALMAMA",
                    "article": "ÇAP Yönergesi Madde 9-(1)/d",
                    "message": (
                        f"İzin/kayıt dondurma dışında üst üste {no_course_terms} dönem ders alınmadığı için "
                        f"kayıt silme koşulu oluşmuştur (eşik: {max_no_course} dönem)."
                    ),
                }
            )

        if drop_count >= 2 and major_gano < second_drop:
            warnings.append(
                {
                    "level": "KRITIK",
                    "code": "CAP_IKINCI_KEZ_GANO_DUSUSU",
                    "article": "ÇAP Yönergesi Madde 9-(1)/e",
                    "message": (
                        f"Anadal GANO ({major_gano:.2f}) ikinci kez {second_drop:.2f} eşiğinin altına düşmüştür. "
                        "ÇAP kaydının silinmesi koordinatör değerlendirmesine sunulmalıdır."
                    ),
                }
            )
        elif major_gano < single_drop:
            warnings.append(
                {
                    "level": "UYARI",
                    "code": "CAP_BIR_DEFA_GANO_DUSUSU",
                    "article": "ÇAP Yönergesi Madde 9-(1)/e",
                    "message": (
                        f"Anadal GANO ({major_gano:.2f}), bir defaya mahsus izin verilen {single_drop:.2f} "
                        f"alt sınırının altındadır. Tekrar {second_drop:.2f} altına düşmesi halinde kayıt silme riski doğar."
                    ),
                }
            )
        elif major_gano < grad_min:
            warnings.append(
                {
                    "level": "UYARI",
                    "code": "CAP_MEZUNIYET_GANO_ALTI",
                    "article": "ÇAP Yönergesi Madde 8-(1)/c",
                    "message": (
                        f"Anadal GANO ({major_gano:.2f}), ÇAP mezuniyeti için gereken {grad_min:.2f} "
                        "eşiğini henüz sağlamamaktadır."
                    ),
                }
            )

        if completed_ects >= required_ects and summary["remaining_courses"] == 0 and major_gano >= grad_min:
            require_major_grad = bool(rules.get("require_major_graduation", True))
            if major_graduated or not require_major_grad:
                warnings.append(
                    {
                        "level": "BILGI",
                        "code": "CAP_MEZUNIYET_UYGUN",
                        "article": "ÇAP Yönergesi Madde 8-(1)/c-ç",
                        "message": (
                            f"Protokol dersleri ({completed_ects}/{required_ects} AKTS), anadal mezuniyet şartı ve "
                            f"GANO ({major_gano:.2f} >= {grad_min:.2f}) sağlanmıştır. ÇAP mezuniyet kararı verilebilir."
                        ),
                    }
                )
            else:
                warnings.append(
                    {
                        "level": "BILGI",
                        "code": "CAP_ANADAL_MEZUNIYETI_BEKLENIYOR",
                        "article": "ÇAP Yönergesi Madde 8-(1)/ç",
                        "message": "ÇAP dersleri tamamlandı ancak anadal mezuniyet hakkı elde edilmeden ÇAP diploması verilemez.",
                    }
                )

    else:  # YDP
        min_major = float(rules.get("min_major_gano", 2.30))
        min_minor = float(rules.get("min_minor_gano", 2.00))
        max_low_minor_terms = int(rules.get("max_consecutive_low_minor_gano_terms", 2))
        max_no_course = int(rules.get("max_consecutive_no_course_terms", 2))
        min_courses = int(rules.get("min_courses", 6))
        low_minor_terms = int(student["consecutive_low_minor_gano_terms"])

        if student["status"] != "DONDURULDU" and no_course_terms >= max_no_course:
            warnings.append(
                {
                    "level": "KRITIK",
                    "code": "YDP_IKI_DONEM_DERS_ALMAMA",
                    "article": "Yan Dal Yönergesi Madde 7-(4)",
                    "message": (
                        f"İzin almadan üst üste {no_course_terms} dönem ders alınmadığı için "
                        f"yandal kayıt silme uyarısı oluşmuştur (eşik: {max_no_course} dönem)."
                    ),
                }
            )

        if major_gano < min_major:
            warnings.append(
                {
                    "level": "KRITIK",
                    "code": "YDP_ANADAL_GANO_ALTI",
                    "article": "Yan Dal Yönergesi Madde 7-(5)",
                    "message": (
                        f"Anadal GANO ({major_gano:.2f}), yandal sürdürme eşiği olan {min_major:.2f} "
                        "altına düşmüştür. Kayıt silme kararı için koordinatör incelemesi gerekir."
                    ),
                }
            )

        if low_minor_terms >= max_low_minor_terms and program_gano < min_minor:
            warnings.append(
                {
                    "level": "KRITIK",
                    "code": "YDP_PROGRAM_GANO_ALTI",
                    "article": "Yan Dal Yönergesi Madde 7-(6)",
                    "message": (
                        f"Yandal GANO ({program_gano:.2f}) üst üste {low_minor_terms} dönem {min_minor:.2f} "
                        "altında kaldığı için kayıt silme koşulu oluşmuştur."
                    ),
                }
            )

        if completed_ects < required_ects or completed_courses < min_courses:
            warnings.append(
                {
                    "level": "BILGI",
                    "code": "YDP_SUREC_DEVAM",
                    "article": "Yan Dal Yönergesi Madde 5-(1)/g",
                    "message": (
                        f"Yandal sertifikası için asgari {required_ects} AKTS ve {min_courses} ders gerekir "
                        f"(mevcut onaylı: {completed_ects} AKTS, {completed_courses} ders)."
                    ),
                }
            )
        elif program_gano >= min_minor and major_gano >= min_major:
            require_major_grad = bool(rules.get("require_major_graduation", True))
            if major_graduated or not require_major_grad:
                warnings.append(
                    {
                        "level": "BILGI",
                        "code": "YDP_SERTIFIKA_UYGUN",
                        "article": "Yan Dal Yönergesi Madde 7-(8)",
                        "message": (
                            f"Anadal mezuniyet şartı, {completed_ects} AKTS / {completed_courses} ders ve "
                            f"{program_gano:.2f} Yandal GANO (>= {min_minor:.2f}) sağlanmıştır. Yan Dal Sertifikası kararı verilebilir."
                        ),
                    }
                )
            else:
                warnings.append(
                    {
                        "level": "BILGI",
                        "code": "YDP_ANADAL_MEZUNIYETI_BEKLENIYOR",
                        "article": "Yan Dal Yönergesi Madde 7-(8)",
                        "message": "Yandal ders yükü ve not şartı sağlandı; Yan Dal Sertifikası için anadal mezuniyeti beklenmektedir.",
                    }
                )

    if any(w["level"] == "KRITIK" for w in warnings):
        overall = "KRITIK"
    elif any(w["level"] == "UYARI" for w in warnings):
        overall = "UYARI"
    else:
        overall = "UYGUN"

    snapshot = {
        "version_no": active_rule["version_no"],
        "title": active_rule["title"],
        "effective_date": active_rule["effective_date"],
        "senate_ref": active_rule["senate_ref"],
        "article_ref": active_rule["article_ref"],
        "rules": rules,
    }

    checked_at = now_tr_str()
    check_id = None
    if persist:
        check_id = db.insert_returning_id(
            """
            INSERT INTO rule_checks (
                student_id, term, rule_version_id, rule_version_snapshot_json,
                major_gano, program_gano, completed_ects, completed_courses,
                required_ects, consecutive_no_course_terms, major_gano_drop_count,
                warnings_json, overall_status, checked_by, checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                student_id,
                term,
                active_rule["id"],
                json.dumps(snapshot, ensure_ascii=False),
                major_gano,
                program_gano,
                completed_ects,
                completed_courses,
                required_ects,
                no_course_terms,
                drop_count,
                json.dumps(warnings, ensure_ascii=False),
                overall,
                checked_by,
                checked_at,
            ),
        )

    return {
        "id": check_id,
        "student_id": student_id,
        "term": term,
        "rule_version_id": active_rule["id"],
        "rule_version_snapshot": snapshot,
        "major_gano": major_gano,
        "program_gano": program_gano,
        "completed_ects": completed_ects,
        "completed_courses": completed_courses,
        "required_ects": required_ects,
        "warnings": warnings,
        "overall_status": overall,
        "checked_by": checked_by,
        "checked_at": checked_at,
    }
