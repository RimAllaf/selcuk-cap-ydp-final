/* Ortak istemci yardımcıları: XSS kaçışı, CSRF korumalı API istemcisi, toast ve SSE */
(function (window) {
  "use strict";

  const state = {
    user: null,
    csrfToken: "",
    eventSource: null,
  };

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function showToast(message, type = "info", duration = 4000) {
    let stack = document.getElementById("toast-stack");
    if (!stack) {
      stack = document.createElement("div");
      stack.id = "toast-stack";
      stack.className = "toast-stack";
      document.body.appendChild(stack);
    }
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    stack.appendChild(el);
    setTimeout(() => el.remove(), duration);
  }

  async function api(url, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = Object.assign({}, options.headers || {});
    if (method !== "GET" && method !== "HEAD" && state.csrfToken) {
      headers["X-CSRF-Token"] = state.csrfToken;
    }
    let body = options.body;
    if (body && !(body instanceof FormData) && typeof body === "object") {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    const res = await fetch(url, {
      method,
      headers,
      body,
      credentials: "same-origin",
      cache: "no-store",
    });
    const text = await res.text();
    let data = {};
    try {
      data = text ? JSON.parse(text) : {};
    } catch {
      data = { error: "Sunucudan beklenmeyen bir yanıt alındı." };
    }
    if (!res.ok) {
      const err = new Error(data.error || `İstek başarısız (HTTP ${res.status})`);
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  async function requireSession(expectedRole) {
    try {
      const me = await api("/api/me");
      state.user = me;
      state.csrfToken = me.csrf_token || "";
      if (expectedRole && me.role !== expectedRole) {
        window.location.href = "/index.html";
        return null;
      }
      return me;
    } catch {
      window.location.href = "/index.html";
      return null;
    }
  }

  async function logout() {
    try {
      await api("/api/logout", { method: "POST" });
    } catch {}
    window.location.href = "/index.html";
  }

  function connectEvents(handlers) {
    if (typeof EventSource === "undefined") return;
    if (state.eventSource) {
      try { state.eventSource.close(); } catch {}
    }
    const es = new EventSource("/api/events");
    state.eventSource = es;
    if (handlers.onStateChange) {
      es.addEventListener("state_change", (ev) => {
        try { handlers.onStateChange(JSON.parse(ev.data)); } catch {}
      });
    }
    if (handlers.onNewMessage) {
      es.addEventListener("new_message", (ev) => {
        try { handlers.onNewMessage(JSON.parse(ev.data)); } catch {}
      });
    }
  }

  function statusBadge(status) {
    const map = {
      ONAYLI_KILITLI: ["badge-success", "Onaylı ve Kilitli"],
      ONAYLANDI: ["badge-success", "Onaylandı"],
      UYGUN: ["badge-success", "Uygun"],
      AKTIF: ["badge-success", "Aktif"],
      MEZUN: ["badge-success", "Mezun"],
      SERTIFIKA_ALDI: ["badge-success", "Sertifika Aldı"],
      ONAY_BEKLIYOR: ["badge-warning", "Onay Bekliyor"],
      DUZELTME_ISTENDI: ["badge-warning", "Düzeltme İstendi"],
      UYARI: ["badge-warning", "Uyarı"],
      ACIK: ["badge-warning", "Açık Talep"],
      YANITLANDI: ["badge-info", "Yanıtlandı"],
      PLANLANDI: ["badge-info", "Planlandı"],
      REDDEDILDI: ["badge-danger", "Reddedildi"],
      KRITIK: ["badge-danger", "Kritik Uyarı"],
      KAYDI_SILINDI: ["badge-danger", "Kaydı Silindi"],
      IPTAL_EDILDI: ["badge-muted", "İptal Edildi"],
      DONDURULDU: ["badge-muted", "Donduruldu"],
      AYRILDI: ["badge-muted", "Ayrıldı"],
    };
    const [cls, label] = map[status] || ["badge-navy", status || "-"];
    return `<span class="badge ${cls}">${esc(label)}</span>`;
  }

  function docTypeLabel(code) {
    const map = {
      DONEM_SONU_TRANSKRIPT: "Dönem Sonu Transkripti",
      PROTOKOL_FORMU: "İmzalı Protokol Formu",
      FORM01: "FORM01 Ders Kayıt Formu",
      "MUAFİYET_FORMU": "Özel Şartlı Ders Muafiyet Formu",
      EK_BELGE: "Ek Belge",
      MESAJ_EKI: "Mesaj Eki",
    };
    return map[code] || code;
  }

  function decisionLabel(code) {
    const map = {
      MEZUNIYET: "ÇAP Mezuniyet Kararı",
      YANDAL_SERTIFIKASI: "Yan Dal Sertifikası Kararı",
      KAYIT_SILME: "Programdan Kayıt Silme Kararı",
      KAYIT_DONDURMA: "Kayıt Dondurma Kararı",
      AYRILMA: "Kendi İsteği ile Ayrılma",
    };
    return map[code] || code;
  }

  function programLabel(code) {
    if (code === "CAP") return "ÇAP";
    if (code === "YDP") return "YDP";
    return code || "-";
  }

  function roleLabel(role) {
    const map = {
      coordinator: "Koordinatör",
      chair: "Bölüm Başkanı",
      student: "Öğrenci",
      system: "Sistem",
      anonymous: "Anonim",
    };
    return map[role] || role || "-";
  }

  function slotLabel(slotCode) {
    if (!slotCode) return "-";
    const mCap = /^SLOT-(\d+)-TS(\d+)$/.exec(slotCode);
    if (mCap) return `${mCap[1]}. Yarıyıl Teknik Seçmeli (Yuva ${mCap[2]})`;
    const mYdp = /^YDP-SLOT-TS(\d+)$/.exec(slotCode);
    if (mYdp) return `Yandal Teknik Seçmeli (Yuva ${mYdp[1]})`;
    if (slotCode.startsWith("YDP-")) return slotCode.slice(4);
    return slotCode;
  }

  function actionLabel(action) {
    const map = {
      OTURUM_ACILDI: "Oturum Açıldı",
      OTURUM_KAPATILDI: "Oturum Kapatıldı",
      BASARISIZ_GIRIS: "Başarısız Giriş Denemesi",
      OGRENCI_KAYDEDILDI: "Öğrenci Kaydedildi",
      OGRENCI_GUNCELLENDI: "Öğrenci Bilgisi Güncellendi",
      CSV_TOPLU_AKTARIM: "CSV Toplu Aktarım",
      DERS_DENEMESI_EKLENDI: "Ders / Not Bildirimi Eklendi",
      DERS_MUAFİYET_ONAYLANDI: "Ders Muafiyeti Onaylandı",
      DERS_DUZELTME_GONDERILDI: "Ders Düzeltmesi Gönderildi",
      DERS_INCELEME_ONAYLI_KILITLI: "Ders Onaylandı ve Kilitlendi",
      DERS_INCELEME_REDDEDILDI: "Ders Reddedildi",
      DERS_INCELEME_DUZELTME_ISTENDI: "Ders İçin Düzeltme İstendi",
      DERS_INCELEME_IPTAL_EDILDI: "Ders Kaydı İptal Edildi",
      YONERGE_SURUMU_OLUSTURULDU: "Yönerge Sürümü Oluşturuldu",
      YONERGE_SURUMU_GUNCELLENDI: "Yönerge Sürümü Güncellendi",
      YONERGE_KONTROLU_CALISTIRILDI: "Yönerge Kontrolü Çalıştırıldı",
      EK_BELGE_TALEP_EDILDI: "Ek Belge Talep Edildi",
      BELGE_YUKLENDI: "Belge Yüklendi",
      BELGE_YENI_SURUM_YUKLENDI: "Belge Yeni Sürüm Yüklendi",
      BELGE_ONAYLI_KILITLI: "Belge Onaylandı ve Kilitlendi",
      BELGE_REDDEDILDI: "Belge Reddedildi",
      BELGE_DUZELTME_ISTENDI: "Belge İçin Düzeltme İstendi",
      BELGE_IPTAL_EDILDI: "Belge İptal Edildi",
      MESAJ_GONDERILDI: "Mesaj Gönderildi",
      KARAR_KAYDEDILDI_MEZUNIYET: "ÇAP Mezuniyet Kararı Kaydedildi",
      KARAR_KAYDEDILDI_YANDAL_SERTIFIKASI: "Yan Dal Sertifikası Kararı Kaydedildi",
      KARAR_KAYDEDILDI_KAYIT_SILME: "Kayıt Silme Kararı Kaydedildi",
      KARAR_KAYDEDILDI_KAYIT_DONDURMA: "Kayıt Dondurma Kararı Kaydedildi",
      KARAR_KAYDEDILDI_AYRILMA: "Ayrılma Kararı Kaydedildi",
      KARAR_IPTAL_EDILDI: "Karar İptal Edildi",
      MUFREDAT_SURUMU_OLUSTURULDU: "Müfredat Sürümü Oluşturuldu",
      KATALOG_DERSI_EKLENDI: "Katalog Dersi Eklendi",
      KATALOG_DERSI_GUNCELLENDI: "Katalog Dersi Güncellendi",
    };
    return map[action] || action;
  }

  const FIELD_LABELS_TR = {
    grad_min_major_gano: "Mezuniyet Anadal GANO",
    single_drop_major_gano: "1 Defalık Alt GANO",
    second_drop_major_gano: "2. Kez Silme Eşiği",
    max_consecutive_no_course_terms: "Ders Almama Sınırı (Dönem)",
    max_study_years: "Azami Süre (Yıl)",
    protocol_total_ects: "Protokol Toplam AKTS",
    require_major_graduation: "Anadal Mezuniyeti Zorunlu",
    min_major_gano: "Anadal GANO Alt Sınırı",
    min_minor_gano: "Yandal GANO Alt Sınırı",
    max_consecutive_low_minor_gano_terms: "Düşük Yandal GANO Sınırı (Dönem)",
    min_ects: "Asgari AKTS",
    min_courses: "Asgari Ders Sayısı",
    extra_semesters_after_major: "Ek Süre (Yarıyıl)",
    status: "Durum",
    student_status: "Öğrenci Durumu",
    letter_grade: "Harf Notu",
    course_code: "Ders Kodu",
    slot_code: "Yuva",
    term: "Dönem",
    attempt_no: "Deneme",
    is_exemption: "Muafiyet",
    footnote: "Dipnot",
    program_type: "Program",
    version_no: "Sürüm",
    article_ref: "Yönerge Maddesi",
    original_name: "Dosya",
    doc_type: "Belge Türü",
    doc_group_id: "Belge Grubu",
    size_bytes: "Boyut (Bayt)",
    sha256: "Özet (SHA-256)",
    review_note: "İnceleme Notu",
    student_id: "Öğrenci No",
    full_name: "Ad Soyad",
    major_dept: "Anadal",
    major_gano: "Anadal GANO",
    major_gano_drop_count: "GANO Düşüş Sayısı",
    consecutive_no_course_terms: "Ders Alınmayan Dönem",
    major_graduated: "Anadal Mezuniyeti",
    overall_status: "Sonuç",
    warnings_count: "Uyarı Sayısı",
    rule_version_no: "Yönerge Sürümü",
    decision_type: "Karar Türü",
    decision_no: "Karar No",
    title: "Başlık",
    due_date: "Son Tarih",
    body_preview: "Mesaj Özeti",
    attachment_doc_id: "Ek Belge No",
    mode: "Aktarım Türü",
    imported: "Aktarılan",
    skipped_count: "Atlanan",
    code: "Kod",
    name: "Ad",
    semester: "Yarıyıl",
    ects: "AKTS",
    credit: "Kredi",
    course_type: "Tür",
    is_active: "Aktif",
    version_label: "Sürüm Adı",
    senate_ref: "Senato Kararı",
    locked: "Hesap Kilitlendi",
    remaining_attempts: "Kalan Deneme",
  };

  function formatScalarTR(key, val) {
    if (val === null || val === undefined || val === "") return "-";
    if (typeof val === "boolean") return val ? "Evet" : "Hayır";
    if (key === "is_active" || key === "major_graduated" || key === "is_exemption") {
      return Number(val) === 1 || val === true ? "Evet" : "Hayır";
    }
    if (key === "program_type") return programLabel(val);
    if (key === "doc_type") return docTypeLabel(val);
    if (key === "decision_type") return decisionLabel(val);
    if (key === "slot_code") return slotLabel(val);
    if (key === "mode") return val === "students" ? "Öğrenciler" : (val === "courses" ? "Dersler" : val);
    if (key === "version_no" || key === "rule_version_no") return `v${val}`;
    const statusMap = {
      ONAYLI_KILITLI: "Onaylı ve Kilitli",
      ONAY_BEKLIYOR: "Onay Bekliyor",
      DUZELTME_ISTENDI: "Düzeltme İstendi",
      REDDEDILDI: "Reddedildi",
      IPTAL_EDILDI: "İptal Edildi",
      ONAYLANDI: "Onaylandı",
      AKTIF: "Aktif",
      MEZUN: "Mezun",
      SERTIFIKA_ALDI: "Sertifika Aldı",
      KAYDI_SILINDI: "Kaydı Silindi",
      DONDURULDU: "Donduruldu",
      AYRILDI: "Ayrıldı",
      UYGUN: "Uygun",
      UYARI: "Uyarı",
      KRITIK: "Kritik Uyarı",
    };
    if ((key === "status" || key === "student_status" || key === "overall_status") && statusMap[val]) {
      return statusMap[val];
    }
    return String(val);
  }

  function formatRulesHtml(rulesObj) {
    if (!rulesObj || typeof rulesObj !== "object") return `<span class="muted">-</span>`;
    const entries = Object.entries(rulesObj);
    if (!entries.length) return `<span class="muted">-</span>`;
    return `<div class="kv-list">${entries
      .map(([k, v]) => `<span class="kv-chip"><strong>${esc(FIELD_LABELS_TR[k] || k)}:</strong> ${esc(formatScalarTR(k, v))}</span>`)
      .join("")}</div>`;
  }

  function formatAuditObjectHtml(obj) {
    if (!obj || typeof obj !== "object") return `<span class="muted">-</span>`;
    const chips = [];
    for (const [k, v] of Object.entries(obj)) {
      if (v === null || v === undefined || v === "") continue;
      if (k === "rules" && typeof v === "object") {
        for (const [rk, rv] of Object.entries(v)) {
          chips.push(`<span class="kv-chip"><strong>${esc(FIELD_LABELS_TR[rk] || rk)}:</strong> ${esc(formatScalarTR(rk, rv))}</span>`);
        }
      } else if (typeof v === "object") {
        continue;
      } else {
        chips.push(`<span class="kv-chip"><strong>${esc(FIELD_LABELS_TR[k] || k)}:</strong> ${esc(formatScalarTR(k, v))}</span>`);
      }
    }
    return chips.length ? `<div class="kv-list">${chips.join("")}</div>` : `<span class="muted">-</span>`;
  }

  function formatWarningsHtml(warnings) {
    if (!Array.isArray(warnings) || !warnings.length) {
      return `<span class="badge badge-success">Uyarı Yok</span>`;
    }
    const levelMap = {
      KRITIK: ["badge-danger", "Kritik"],
      UYARI: ["badge-warning", "Uyarı"],
      BILGI: ["badge-info", "Bilgi"],
    };
    return `<div class="warn-list">${warnings
      .map((w) => {
        const [cls, lbl] = levelMap[w.level] || ["badge-navy", w.level || "Bilgi"];
        return `<div class="warn-item"><span class="badge ${cls}">${esc(lbl)}</span> <strong>${esc(w.article || "")}:</strong> ${esc(w.message || "")}</div>`;
      })
      .join("")}</div>`;
  }

  function initTabs(containerSelector = ".tabs-bar") {
    const bar = document.querySelector(containerSelector);
    if (!bar) return;
    bar.addEventListener("click", (ev) => {
      const btn = ev.target.closest(".tab-btn");
      if (!btn) return;
      const target = btn.getAttribute("data-tab");
      bar.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      const panel = document.getElementById(`tab-${target}`);
      if (panel) panel.classList.add("active");
      document.dispatchEvent(new CustomEvent("tab-changed", { detail: { tab: target } }));
    });
  }

  function bindModalClose(backdropId) {
    const el = document.getElementById(backdropId);
    if (!el) return;
    el.addEventListener("click", (ev) => {
      if (ev.target === el || ev.target.closest("[data-close-modal]")) {
        el.classList.remove("open");
      }
    });
  }

  window.CapApp = {
    state,
    esc,
    showToast,
    api,
    requireSession,
    logout,
    connectEvents,
    statusBadge,
    docTypeLabel,
    decisionLabel,
    programLabel,
    roleLabel,
    slotLabel,
    actionLabel,
    formatRulesHtml,
    formatAuditObjectHtml,
    formatWarningsHtml,
    initTabs,
    bindModalClose,
  };
})(window);
