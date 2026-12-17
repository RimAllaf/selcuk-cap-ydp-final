/* Öğrenci Paneli Denetleyicisi */
document.addEventListener("DOMContentLoaded", async () => {
  const {
    api, esc, showToast, requireSession, logout, connectEvents, statusBadge,
    docTypeLabel, decisionLabel, slotLabel, formatWarningsHtml, formatRulesHtml,
    initTabs, bindModalClose,
  } = window.CapApp;

  const me = await requireSession("student");
  if (!me) return;

  document.getElementById("hdr-user-name").textContent = me.full_name;
  document.getElementById("hdr-student-id").textContent = `(${me.student_id})`;
  document.getElementById("btn-logout").addEventListener("click", logout);

  initTabs();
  bindModalClose("modal-course");
  bindModalClose("modal-upload");
  bindModalClose("modal-resubmit");

  let detail = null;
  let catalog = [];

  async function loadAll() {
    const [stData, currData] = await Promise.all([
      api(`/api/students/${encodeURIComponent(me.student_id)}`),
      api("/api/curriculum"),
    ]);
    detail = stData;
    catalog = (currData.courses || []).filter((c) => c.is_active);
    renderAll();
  }

  function renderAll() {
    if (!detail) return;
    const st = detail.student;
    const sum = detail.summary;

    document.getElementById("hdr-program-badge").textContent = st.program_type === "CAP" ? "ÇAP ÖĞRENCİSİ" : "YDP ÖĞRENCİSİ";
    document.getElementById("st-title").textContent = `${st.full_name} — ${st.program_type === "CAP" ? "Çift Anadal (ÇAP)" : "Yan Dal (YDP)"} Takibi`;
    document.getElementById("st-subtitle").textContent = `Anadal: ${st.major_dept} · Hedef: ${st.target_dept} · Kabul Dönemi: ${st.admission_term}`;
    document.getElementById("st-status-badge").innerHTML = statusBadge(st.status);
    document.getElementById("btn-print-form01").href = `/print-form01.html?student_id=${encodeURIComponent(st.student_id)}`;

    document.getElementById("kpi-ects").textContent = `${sum.completed_ects} / ${sum.required_ects}`;
    document.getElementById("kpi-ects-bar").style.width = `${sum.progress_pct}%`;
    document.getElementById("kpi-courses").textContent = `${sum.completed_courses} / ${sum.remaining_courses}`;
    document.getElementById("kpi-gano").textContent = `${Number(st.major_gano).toFixed(2)} / ${Number(sum.program_gano).toFixed(2)}`;
    document.getElementById("kpi-pending").textContent = String(sum.pending_count);

    // Anlık yönerge uyarıları
    const warnBox = document.getElementById("st-live-warnings");
    const warnings = detail.live_check?.warnings || [];
    if (warnings.length === 0) {
      warnBox.innerHTML = `<div class="alert alert-UYGUN"><strong>Durum Uygun:</strong> Aktif yönerge sürümüne (v${esc(detail.active_rule.version_no)}) göre herhangi bir uyarı bulunmamaktadır.</div>`;
    } else {
      warnBox.innerHTML = warnings
        .map((w) => `<div class="alert alert-${esc(w.level)}"><strong>${esc(w.article)}:</strong> ${esc(w.message)}</div>`)
        .join("");
    }

    renderAttempts();
    renderProtocol();
    renderDocRequests();
    renderDocs();
    renderMessages();
    renderChecksAndDecisions();
    populateCourseModalOptions();
  }

  function renderAttempts() {
    const tbody = document.getElementById("attempts-tbody");
    const rows = detail.attempts || [];
    document.getElementById("cnt-attempts").textContent = String(rows.length);
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-state">Henüz ders veya not kaydı bulunmamaktadır.</td></tr>`;
      return;
    }
    tbody.innerHTML = rows
      .map((a) => {
        const canFix = a.status === "DUZELTME_ISTENDI";
        return `
          <tr>
            <td class="mono"><strong>${esc(a.course_code)}</strong></td>
            <td>${esc(a.course_name)}${a.is_exemption ? ` <span class="badge badge-gold">Dipnot ${esc(a.exemption_footnote || "")} Muaf</span>` : ""}</td>
            <td>${esc(slotLabel(a.slot_code))}</td>
            <td>${esc(a.term)}</td>
            <td><span class="badge badge-navy">${esc(a.attempt_no)}. Deneme</span></td>
            <td><strong>${esc(a.ects)}</strong></td>
            <td><strong>${esc(a.letter_grade)}</strong></td>
            <td>${statusBadge(a.status)}</td>
            <td>
              <div style="font-size:12px; color:#52627a;">${esc(a.reason || "-")}</div>
              ${canFix ? `<button type="button" class="btn btn-warning btn-sm mt-2" data-resubmit-id="${esc(a.id)}">Düzelt ve Tekrar Gönder</button>` : ""}
            </td>
          </tr>
        `;
      })
      .join("");
  }

  function renderProtocol() {
    const tbody = document.getElementById("protocol-tbody");
    const items = detail.protocol_items || [];
    const completedKeys = new Set(detail.summary.completed_keys || []);
    const pendingKeys = new Set(
      (detail.attempts || []).filter((a) => a.status === "ONAY_BEKLIYOR").map((a) => a.slot_code || a.course_code)
    );
    if (!items.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="empty-state">Protokol ders listesi tanımlı değil.</td></tr>`;
      return;
    }
    const isYdp = detail.student?.program_type === "YDP";
    const ydpDone =
      isYdp &&
      Number(detail.summary.completed_ects) >= Number(detail.summary.required_ects) &&
      Number(detail.summary.remaining_courses) === 0;
    const defaultLabel = isYdp ? (ydpDone ? "İsteğe Bağlı (Havuz)" : "Havuzda (Seçilebilir)") : "Alınacak";
    tbody.innerHTML = items
      .map((p) => {
        const key = p.slot_code || p.course_code;
        let badge = `<span class="badge badge-muted">${defaultLabel}</span>`;
        if (completedKeys.has(key)) badge = `<span class="badge badge-success">Tamamlandı</span>`;
        else if (pendingKeys.has(key)) badge = `<span class="badge badge-warning">Onay Bekliyor</span>`;

        return `
          <tr>
            <td>${esc(p.semester)}. Yarıyıl</td>
            <td><strong>${esc(p.course_code || slotLabel(p.slot_code))}</strong></td>
            <td>${esc(p.title)}${p.is_elective_slot ? ` <span class="badge badge-info">Seçmeli Yuva</span>` : ""}</td>
            <td><strong>${esc(p.ects)}</strong></td>
            <td>${badge}</td>
            <td style="font-size:12px; color:#52627a;">${esc(p.exemption_note || "-")}</td>
          </tr>
        `;
      })
      .join("");
  }

  function renderDocRequests() {
    const tbody = document.getElementById("doc-requests-tbody");
    const reqs = detail.document_requests || [];
    if (!reqs.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="empty-state">Koordinatör tarafından oluşturulmuş ek belge talebi bulunmamaktadır.</td></tr>`;
      return;
    }
    tbody.innerHTML = reqs
      .map((r) => `
        <tr>
          <td><strong>${esc(docTypeLabel(r.doc_type))}</strong></td>
          <td>
            <strong>${esc(r.title)}</strong>
            <div class="muted" style="font-size:12px;">${esc(r.description)}</div>
          </td>
          <td>${esc(r.due_date || "-")}</td>
          <td>${statusBadge(r.status)}</td>
          <td>
            ${r.status === "ACIK" ? `<button type="button" class="btn btn-primary btn-sm" data-answer-req="${esc(r.id)}" data-req-type="${esc(r.doc_type)}">Belge Yükle</button>` : `<span class="muted">Tamamlandı</span>`}
          </td>
        </tr>
      `)
      .join("");
  }

  function renderDocs() {
    const tbody = document.getElementById("docs-tbody");
    const docs = (detail.documents || []).filter((d) => d.doc_type !== "MESAJ_EKI");
    document.getElementById("cnt-docs").textContent = String(docs.length);
    if (!docs.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="empty-state">Henüz yüklenmiş belge bulunmamaktadır.</td></tr>`;
      return;
    }
    tbody.innerHTML = docs
      .map((d) => `
        <tr style="${d.is_latest ? "" : "opacity:0.72; background:#f8fafc;"}">
          <td><strong>${esc(docTypeLabel(d.doc_type))}</strong></td>
          <td>${esc(d.original_name)}</td>
          <td><span class="badge ${d.is_latest ? "badge-gold" : "badge-muted"}">v${esc(d.version_no)}${d.is_latest ? " · Güncel" : " · Arşiv"}</span></td>
          <td>${esc(d.term || "-")}</td>
          <td class="mono">${esc(d.created_at)}</td>
          <td>${statusBadge(d.status)}</td>
          <td style="font-size:12px;">${esc(d.review_note || "-")}</td>
          <td>
            <div class="toolbar-group">
              <a class="btn btn-outline btn-sm" href="/api/documents/${esc(d.id)}/download">İndir</a>
              ${d.is_latest && d.status !== "ONAYLI_KILITLI" ? `<button type="button" class="btn btn-primary btn-sm" data-new-version="${esc(d.doc_group_id)}" data-doc-type="${esc(d.doc_type)}" data-doc-term="${esc(d.term)}">Yeni Sürüm</button>` : (d.is_latest ? `<span class="badge badge-muted">Kilitli</span>` : "")}
            </div>
          </td>
        </tr>
      `)
      .join("");
  }

  function renderMessages() {
    const box = document.getElementById("chat-box");
    const msgs = detail.messages || [];
    const unread = msgs.filter((m) => m.sender_role === "coordinator" && !m.is_read_by_student).length;
    const badge = document.getElementById("cnt-unread");
    badge.textContent = String(unread);
    badge.style.display = unread > 0 ? "inline-flex" : "none";

    if (!msgs.length) {
      box.innerHTML = `<div class="empty-state">Henüz yazışma bulunmamaktadır. İlk mesajınızı aşağıdan gönderebilirsiniz.</div>`;
      return;
    }
    box.innerHTML = msgs
      .map((m) => {
        const out = m.sender_role === "student";
        const att = m.attachment_doc_id
          ? `<div class="mt-2"><a href="/api/documents/${esc(m.attachment_doc_id)}/download">Ek Belge: ${esc(m.attachment_name || "İndir")}</a></div>`
          : "";
        return `
          <div class="chat-msg ${out ? "outgoing" : ""}">
            <div><strong>${esc(m.sender_name)}</strong></div>
            <div>${esc(m.body)}</div>
            ${att}
            <div class="chat-meta">${esc(m.created_at)}</div>
          </div>
        `;
      })
      .join("");
    box.scrollTop = box.scrollHeight;
  }

  function renderChecksAndDecisions() {
    const cBody = document.getElementById("checks-tbody");
    const checks = detail.rule_checks || [];
    if (!checks.length) {
      cBody.innerHTML = `<tr><td colspan="7" class="empty-state">Henüz kayıtlı yönerge kontrolü bulunmamaktadır.</td></tr>`;
    } else {
      cBody.innerHTML = checks
        .map((c) => {
          const snap = c.rule_version_snapshot || {};
          return `
            <tr>
              <td class="mono">${esc(c.checked_at)}</td>
              <td>${esc(c.term)}</td>
              <td>
                <span class="badge badge-navy">v${esc(snap.version_no)}</span> ${esc(snap.article_ref || "")}
                <div class="mt-2">${formatRulesHtml(snap.rules)}</div>
              </td>
              <td>${Number(c.major_gano).toFixed(2)} / ${Number(c.program_gano).toFixed(2)}</td>
              <td>${esc(c.completed_ects)}/${esc(c.required_ects)} AKTS (${esc(c.completed_courses)} ders)</td>
              <td>${statusBadge(c.overall_status)}</td>
              <td>${formatWarningsHtml(c.warnings)}</td>
            </tr>
          `;
        })
        .join("");
    }

    const dBody = document.getElementById("decisions-tbody");
    const decs = detail.decisions || [];
    if (!decs.length) {
      dBody.innerHTML = `<tr><td colspan="5" class="empty-state">Henüz kayıtlı mezuniyet, sertifika veya durum kararı bulunmamaktadır.</td></tr>`;
    } else {
      dBody.innerHTML = decs
        .map((d) => `
          <tr>
            <td class="mono"><strong>${esc(d.decision_no)}</strong></td>
            <td><strong>${esc(decisionLabel(d.decision_type))}</strong></td>
            <td>${esc(d.decision_date)}</td>
            <td>${statusBadge(d.status)}</td>
            <td>${esc(d.reason)}</td>
          </tr>
        `)
        .join("");
    }
  }

  function populateCourseModalOptions() {
    const slotSel = document.getElementById("c-slot");
    const catSel = document.getElementById("c-catalog");
    const trSel = document.getElementById("c-transcript");

    slotSel.innerHTML = `<option value="">-- Genel / Protokol Dışı --</option>` +
      (detail.protocol_items || [])
        .map((p) => `<option value="${esc(p.slot_code)}" data-code="${esc(p.course_code || "")}">${esc(slotLabel(p.slot_code))} · ${esc(p.title)} (${esc(p.ects)} AKTS)</option>`)
        .join("");

    catSel.innerHTML = `<option value="">-- Ders Seçiniz --</option>` +
      catalog
        .map((c) => `<option value="${esc(c.code)}" data-name="${esc(c.name)}" data-ects="${esc(c.ects)}">${esc(c.code)} - ${esc(c.name)} (${esc(c.ects)} AKTS · ${esc(c.course_type)})</option>`)
        .join("");

    const transcripts = (detail.documents || []).filter(
      (d) => d.doc_type === "DONEM_SONU_TRANSKRIPT" && d.is_latest && d.status !== "REDDEDILDI" && d.status !== "IPTAL_EDILDI"
    );
    const trOpts = `<option value="">-- Transkript Belgesi Seçiniz --</option>` +
      transcripts
        .map((d) => `<option value="${esc(d.id)}">${esc(d.original_name)} (${esc(d.term || "Dönem belirtilmemiş")} · v${esc(d.version_no)})</option>`)
        .join("");
    trSel.innerHTML = trOpts;
    const rsTrSel = document.getElementById("rs-transcript");
    if (rsTrSel) rsTrSel.innerHTML = trOpts;
  }

  // Protokol dersi seçilince katalogda eşleşeni otomatik seç
  document.getElementById("c-slot").addEventListener("change", (ev) => {
    const opt = ev.target.selectedOptions[0];
    const code = opt?.getAttribute("data-code");
    if (code) document.getElementById("c-catalog").value = code;
  });

  document.getElementById("c-grade").addEventListener("change", (ev) => {
    document.getElementById("c-transcript-wrap").style.display = ev.target.value === "-" ? "none" : "block";
  });

  document.getElementById("btn-open-course-modal").addEventListener("click", () => {
    document.getElementById("course-form").reset();
    document.getElementById("c-transcript-wrap").style.display = "none";
    document.getElementById("modal-course").classList.add("open");
  });

  document.getElementById("course-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const catSel = document.getElementById("c-catalog");
    const opt = catSel.selectedOptions[0];
    if (!catSel.value) {
      showToast("Lütfen katalogdan bir ders seçiniz.", "warning");
      return;
    }
    const grade = document.getElementById("c-grade").value;
    const trId = document.getElementById("c-transcript").value;
    if (grade !== "-" && !trId) {
      showToast("Harf notu bildirmek için dönem sonu transkripti seçmelisiniz.", "warning");
      return;
    }
    try {
      await api(`/api/students/${encodeURIComponent(me.student_id)}/courses`, {
        method: "POST",
        body: {
          slot_code: document.getElementById("c-slot").value || catSel.value,
          course_code: catSel.value,
          course_name: opt.getAttribute("data-name"),
          ects: Number(opt.getAttribute("data-ects")),
          term: document.getElementById("c-term").value,
          letter_grade: grade,
          transcript_doc_id: trId ? Number(trId) : null,
          reason: document.getElementById("c-reason").value.trim(),
        },
      });
      document.getElementById("modal-course").classList.remove("open");
      showToast("Ders/not bildiriminiz koordinatör onayına iletildi.", "success");
      await loadAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Düzeltme istenen dersi tekrar gönderme modalı
  document.getElementById("rs-grade").addEventListener("change", (ev) => {
    document.getElementById("rs-transcript-wrap").style.display = ev.target.value === "-" ? "none" : "block";
  });

  document.getElementById("attempts-tbody").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-resubmit-id]");
    if (!btn) return;
    const id = Number(btn.getAttribute("data-resubmit-id"));
    const att = (detail.attempts || []).find((a) => Number(a.id) === id);
    if (!att) return;
    document.getElementById("rs-id").value = String(att.id);
    document.getElementById("rs-course").value = `${att.course_code} - ${att.course_name} (${att.term})`;
    document.getElementById("rs-grade").value = att.letter_grade || "-";
    document.getElementById("rs-transcript-wrap").style.display = (att.letter_grade || "-") === "-" ? "none" : "block";
    document.getElementById("rs-transcript").value = att.transcript_doc_id ? String(att.transcript_doc_id) : "";
    document.getElementById("rs-reason").value = "";
    document.getElementById("modal-resubmit").classList.add("open");
  });

  document.getElementById("resubmit-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const id = document.getElementById("rs-id").value;
    const newGrade = document.getElementById("rs-grade").value;
    const trVal = document.getElementById("rs-transcript").value;
    if (newGrade !== "-" && !trVal) {
      showToast("Harf notu bildirmek için dönem sonu transkripti seçmelisiniz.", "warning");
      return;
    }
    try {
      await api(`/api/courses/${encodeURIComponent(id)}/resubmit`, {
        method: "PATCH",
        body: {
          letter_grade: newGrade,
          transcript_doc_id: trVal ? Number(trVal) : null,
          reason: document.getElementById("rs-reason").value.trim() || "Koordinatör düzeltme isteği doğrultusunda güncellendi.",
        },
      });
      document.getElementById("modal-resubmit").classList.remove("open");
      showToast("Düzeltme koordinatör onayına tekrar gönderildi.", "success");
      await loadAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Belge yükleme modalı
  function openUploadModal({ groupId = "", requestId = "", docType = "DONEM_SONU_TRANSKRIPT", term = "2026-2027 Güz", title = "Yeni Belge Yükle" } = {}) {
    document.getElementById("upload-form").reset();
    document.getElementById("upload-modal-title").textContent = title;
    document.getElementById("u-group-id").value = groupId;
    document.getElementById("u-request-id").value = requestId;
    document.getElementById("u-type").value = docType;
    document.getElementById("u-term").value = term;
    document.getElementById("modal-upload").classList.add("open");
  }

  document.getElementById("btn-open-upload-modal").addEventListener("click", () => openUploadModal());

  document.getElementById("docs-tbody").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-new-version]");
    if (!btn) return;
    openUploadModal({
      groupId: btn.getAttribute("data-new-version"),
      docType: btn.getAttribute("data-doc-type"),
      term: btn.getAttribute("data-doc-term") || "2026-2027 Güz",
      title: "Belge İçin Yeni Sürüm Yükle (Eski Sürüm Arşivlenir)",
    });
  });

  document.getElementById("doc-requests-tbody").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-answer-req]");
    if (!btn) return;
    openUploadModal({
      requestId: btn.getAttribute("data-answer-req"),
      docType: btn.getAttribute("data-req-type") || "EK_BELGE",
      title: "Koordinatör Belge Talebini Yanıtla",
    });
  });

  document.getElementById("upload-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const fileInput = document.getElementById("u-file");
    if (!fileInput.files.length) {
      showToast("Lütfen bir dosya seçiniz.", "warning");
      return;
    }
    const fd = new FormData();
    fd.append("file", fileInput.files[0]);
    fd.append("doc_type", document.getElementById("u-type").value);
    fd.append("term", document.getElementById("u-term").value.trim());
    fd.append("note", document.getElementById("u-note").value.trim());
    if (document.getElementById("u-group-id").value) fd.append("doc_group_id", document.getElementById("u-group-id").value);
    if (document.getElementById("u-request-id").value) fd.append("request_id", document.getElementById("u-request-id").value);

    try {
      await api("/api/documents/upload", { method: "POST", body: fd });
      document.getElementById("modal-upload").classList.remove("open");
      showToast("Belge güvenlik denetiminden geçti ve arşive eklendi.", "success");
      await loadAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Kalıcı ekli mesajlaşma
  document.getElementById("chat-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const bodyEl = document.getElementById("chat-body");
    const fileEl = document.getElementById("chat-file");
    const text = bodyEl.value.trim();
    if (!text && !fileEl.files.length) {
      showToast("Mesaj metni veya ek dosya giriniz.", "warning");
      return;
    }
    try {
      let attId = null;
      if (fileEl.files.length) {
        const fd = new FormData();
        fd.append("file", fileEl.files[0]);
        fd.append("doc_type", "MESAJ_EKI");
        const up = await api("/api/documents/upload", { method: "POST", body: fd });
        attId = up.document.id;
      }
      await api(`/api/students/${encodeURIComponent(me.student_id)}/messages`, {
        method: "POST",
        body: { body: text, attachment_doc_id: attId },
      });
      bodyEl.value = "";
      fileEl.value = "";
      showToast("Mesajınız koordinatöre iletildi.", "success");
      await loadAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  document.addEventListener("tab-changed", async (ev) => {
    if (ev.detail.tab === "messages") {
      try {
        await api(`/api/students/${encodeURIComponent(me.student_id)}/messages/read`, { method: "POST" });
        document.getElementById("cnt-unread").style.display = "none";
      } catch {}
    }
  });

  connectEvents({
    onStateChange: () => loadAll(),
    onNewMessage: (ev) => {
      if (ev.sender_role === "coordinator") {
        showToast(`Koordinatörden yeni mesaj: ${ev.preview || ""}`, "warning", 6000);
      }
      loadAll();
    },
  });

  await loadAll();
});
