/* Koordinatör Paneli Denetleyicisi */
document.addEventListener("DOMContentLoaded", async () => {
  const {
    api, esc, showToast, requireSession, logout, connectEvents, statusBadge,
    docTypeLabel, decisionLabel, programLabel, roleLabel, slotLabel, actionLabel,
    formatRulesHtml, formatAuditObjectHtml, formatWarningsHtml, initTabs, bindModalClose,
  } = window.CapApp;

  const me = await requireSession("coordinator");
  if (!me) return;

  document.getElementById("hdr-user-name").textContent = me.full_name;
  document.getElementById("btn-logout").addEventListener("click", logout);

  initTabs();
  [
    "modal-add-student", "modal-csv", "modal-edit-student", "modal-coord-course",
    "modal-new-rule", "modal-doc-req", "modal-coord-upload", "modal-new-curr",
    "modal-add-cat", "modal-edit-cat", "modal-reason",
  ].forEach(bindModalClose);

  let pendingReasonHandler = null;
  function openReasonModal({ title, label, placeholder, submitText, onConfirm }) {
    document.getElementById("reason-modal-title").textContent = title || "Gerekçeli İşlem";
    document.getElementById("reason-modal-label").textContent = label || "İşlem Gerekçesi (Zorunlu) *";
    const inp = document.getElementById("reason-modal-input");
    inp.value = "";
    inp.placeholder = placeholder || "İşlem gerekçenizi yazınız...";
    document.getElementById("reason-modal-submit").textContent = submitText || "Onayla ve Kaydet";
    pendingReasonHandler = onConfirm;
    document.getElementById("modal-reason").classList.add("open");
    inp.focus();
  }

  document.getElementById("reason-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const val = document.getElementById("reason-modal-input").value.trim();
    if (!val) {
      showToast("Lütfen işlem gerekçesini giriniz.", "warning");
      return;
    }
    const handler = pendingReasonHandler;
    pendingReasonHandler = null;
    document.getElementById("modal-reason").classList.remove("open");
    if (handler) await handler(val);
  });

  let overview = null;
  let selectedStudentId = "";
  let studentDetail = null;
  let curriculumData = null;
  let rulesData = null;

  async function refreshAll() {
    const [ov, curr, rules] = await Promise.all([
      api("/api/overview"),
      api("/api/curriculum"),
      api("/api/rules"),
    ]);
    overview = ov;
    curriculumData = curr;
    rulesData = rules;

    if (!selectedStudentId && ov.students.length > 0) {
      selectedStudentId = ov.students[0].student_id;
    }

    renderKPIs();
    renderStudentsTable();
    populateStudentSelectors();
    renderCurriculum();
    renderRuleVersions();

    if (selectedStudentId) {
      await loadStudentDetail(selectedStudentId);
    }
    await loadAuditLogs();
  }

  async function loadStudentDetail(sid) {
    selectedStudentId = sid;
    ["track-student-sel", "rules-student-sel", "doc-student-sel", "msg-student-sel", "dec-student-sel"].forEach((id) => {
      const el = document.getElementById(id);
      if (el && el.value !== sid) el.value = sid;
    });
    studentDetail = await api(`/api/students/${encodeURIComponent(sid)}`);
    renderTrackingTab();
    renderStudentRuleChecks();
    renderDocsTab();
    renderMessagesTab();
    renderDecisionsTab();
  }

  function renderKPIs() {
    const s = overview.stats;
    document.getElementById("kpi-total").textContent = String(s.total_students);
    document.getElementById("kpi-split").textContent = `${s.cap_students} / ${s.ydp_students}`;
    document.getElementById("kpi-pending").textContent = `${s.pending_courses} / ${s.pending_docs}`;
    document.getElementById("kpi-critical").textContent = String(s.critical_warnings);
    document.getElementById("cnt-tab-courses").textContent = String(s.pending_courses);
    document.getElementById("cnt-tab-docs").textContent = String(s.pending_docs);
    const msgBadge = document.getElementById("cnt-tab-msgs");
    msgBadge.textContent = String(s.unread_messages);
    msgBadge.style.display = s.unread_messages > 0 ? "inline-flex" : "none";
  }

  function renderStudentsTable() {
    const q = (document.getElementById("st-search").value || "").toLowerCase().trim();
    const tbody = document.getElementById("students-tbody");
    const list = (overview.students || []).filter((s) => {
      if (!q) return true;
      return (
        s.student_id.toLowerCase().includes(q) ||
        s.full_name.toLowerCase().includes(q) ||
        s.major_dept.toLowerCase().includes(q) ||
        programLabel(s.program_type).toLowerCase().includes(q)
      );
    });
    if (!list.length) {
      tbody.innerHTML = `<tr><td colspan="10" class="empty-state">Kriterlere uygun kayıtlı öğrenci bulunamadı.</td></tr>`;
      return;
    }
    tbody.innerHTML = list
      .map((s) => `
        <tr>
          <td class="mono"><strong>${esc(s.student_id)}</strong></td>
          <td><strong>${esc(s.full_name)}</strong><div class="muted" style="font-size:11.5px;">${esc(s.email)}</div></td>
          <td><span class="badge ${s.program_type === "CAP" ? "badge-navy" : "badge-gold"}">${esc(programLabel(s.program_type))}</span></td>
          <td>${esc(s.major_dept)}</td>
          <td><strong>${Number(s.major_gano).toFixed(2)}</strong> / ${Number(s.program_gano).toFixed(2)}</td>
          <td>
            <strong>${esc(s.completed_ects)} / ${esc(s.required_ects)} AKTS</strong> (%${esc(s.progress_pct)})
            <div class="progress-wrap" style="height:6px;"><div class="progress-fill" style="width:${esc(s.progress_pct)}%"></div></div>
          </td>
          <td>${esc(s.pending_courses)} ders · ${esc(s.pending_docs)} belge</td>
          <td>${statusBadge(s.overall_status)}</td>
          <td>${statusBadge(s.status)}</td>
          <td>
            <div class="toolbar-group">
              <button type="button" class="btn btn-primary btn-sm" data-open-student="${esc(s.student_id)}">Takibi Aç</button>
              <a class="btn btn-outline btn-sm" href="/print-form01.html?student_id=${encodeURIComponent(s.student_id)}" target="_blank">FORM01</a>
            </div>
          </td>
        </tr>
      `)
      .join("");
  }

  function populateStudentSelectors() {
    const opts = (overview.students || [])
      .map((s) => `<option value="${esc(s.student_id)}">${esc(s.student_id)} · ${esc(s.full_name)} (${esc(programLabel(s.program_type))})${s.unread_messages ? ` [${s.unread_messages} yeni mesaj]` : ""}</option>`)
      .join("");
    ["track-student-sel", "rules-student-sel", "doc-student-sel", "msg-student-sel", "dec-student-sel"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) {
        el.innerHTML = opts;
        if (selectedStudentId) el.value = selectedStudentId;
      }
    });
    const auditSel = document.getElementById("audit-student-filter");
    if (auditSel) {
      const prev = auditSel.value;
      auditSel.innerHTML = `<option value="">Tüm Öğrenciler</option>` + opts;
      auditSel.value = prev;
    }
  }

  function renderTrackingTab() {
    if (!studentDetail) return;
    const st = studentDetail.student;
    const sum = studentDetail.summary;

    document.getElementById("track-summary-box").innerHTML = `
      <div class="alert alert-info">
        <strong>${esc(st.full_name)} (${esc(st.student_id)})</strong> · ${esc(programLabel(st.program_type))} (${esc(st.major_dept)} → ${esc(st.target_dept)}) ·
        Tamamlanan: <strong>${esc(sum.completed_ects)} / ${esc(sum.required_ects)} AKTS</strong> (${esc(sum.completed_courses)} ders, kalan ${esc(sum.remaining_courses)} ders) ·
        Anadal GANO: <strong>${Number(st.major_gano).toFixed(2)}</strong> · Program GANO: <strong>${Number(sum.program_gano).toFixed(2)}</strong> ·
        Anadal Mezuniyeti: <strong>${st.major_graduated ? "Tamamlandı" : "Devam Ediyor"}</strong>
      </div>
    `;

    const attBody = document.getElementById("track-attempts-tbody");
    const attempts = studentDetail.attempts || [];
    if (!attempts.length) {
      attBody.innerHTML = `<tr><td colspan="10" class="empty-state">Bu öğrenci için ders denemesi bulunmamaktadır.</td></tr>`;
    } else {
      attBody.innerHTML = attempts
        .map((a) => {
          const isPending = a.status === "ONAY_BEKLIYOR" || a.status === "DUZELTME_ISTENDI";
          const isLocked = a.status === "ONAYLI_KILITLI";
          const trLink = a.transcript_doc_id
            ? `<a class="btn btn-outline btn-sm" href="/api/documents/${esc(a.transcript_doc_id)}/download">Transkript</a>`
            : `<span class="muted">-</span>`;
          return `
            <tr>
              <td class="mono"><strong>${esc(a.course_code)}</strong></td>
              <td>${esc(a.course_name)}${a.is_exemption ? ` <span class="badge badge-gold">Dipnot ${esc(a.exemption_footnote || "")} Muaf</span>` : ""}<div class="muted" style="font-size:11.5px;">${esc(a.reason || "")}</div></td>
              <td>${esc(slotLabel(a.slot_code))}</td>
              <td>${esc(a.term)}</td>
              <td><span class="badge badge-navy">${esc(a.attempt_no)}. Deneme</span></td>
              <td><strong>${esc(a.ects)}</strong></td>
              <td><strong>${esc(a.letter_grade)}</strong></td>
              <td>${trLink}</td>
              <td>${statusBadge(a.status)}</td>
              <td>
                <div class="toolbar-group">
                  ${isPending ? `<button type="button" class="btn btn-success btn-sm" data-course-review="${esc(a.id)}" data-action="approve">Onayla &amp; Kilitle</button>` : ""}
                  ${isPending ? `<button type="button" class="btn btn-warning btn-sm" data-course-review="${esc(a.id)}" data-action="revision">Düzeltme</button>` : ""}
                  ${isPending ? `<button type="button" class="btn btn-danger btn-sm" data-course-review="${esc(a.id)}" data-action="reject">Reddet</button>` : ""}
                  ${isLocked ? `<button type="button" class="btn btn-outline btn-sm" data-course-review="${esc(a.id)}" data-action="cancel">Gerekçeli İptal</button>` : ""}
                </div>
              </td>
            </tr>
          `;
        })
        .join("");
    }

    const pBody = document.getElementById("track-protocol-tbody");
    const completedKeys = new Set(sum.completed_keys || []);
    const items = studentDetail.protocol_items || [];
    const isYdp = st.program_type === "YDP";
    const ydpDone = isYdp && Number(sum.completed_ects) >= Number(sum.required_ects) && Number(sum.remaining_courses) === 0;
    const remainLabel = isYdp ? (ydpDone ? "İsteğe Bağlı (Havuz)" : "Havuzda (Seçilebilir)") : "Kalan";
    pBody.innerHTML = items
      .map((p) => {
        const done = completedKeys.has(p.slot_code || p.course_code);
        return `
          <tr>
            <td>${esc(p.semester)}. Yarıyıl</td>
            <td><strong>${esc(p.course_code || slotLabel(p.slot_code))}</strong></td>
            <td>${esc(p.title)}${p.is_elective_slot ? ` <span class="badge badge-info">Seçmeli Yuva</span>` : ""}</td>
            <td><strong>${esc(p.ects)}</strong></td>
            <td>${done ? `<span class="badge badge-success">Tamamlandı</span>` : `<span class="badge badge-muted">${remainLabel}</span>`}</td>
            <td style="font-size:12px;">${esc(p.exemption_note || "-")}</td>
          </tr>
        `;
      })
      .join("");

    const slotSel = document.getElementById("cc-slot");
    slotSel.innerHTML = `<option value="">-- Genel --</option>` +
      items.map((p) => `<option value="${esc(p.slot_code)}" data-code="${esc(p.course_code || "")}" data-fn="${esc(p.footnote_no || "")}">${esc(slotLabel(p.slot_code))} · ${esc(p.title)} (${esc(p.ects)} AKTS)</option>`).join("");

    const catSel = document.getElementById("cc-catalog");
    catSel.innerHTML = (curriculumData?.courses || [])
      .filter((c) => c.is_active)
      .map((c) => `<option value="${esc(c.code)}" data-name="${esc(c.name)}" data-ects="${esc(c.ects)}">${esc(c.code)} - ${esc(c.name)} (${esc(c.ects)} AKTS)</option>`)
      .join("");
  }

  function renderCurriculum() {
    if (!curriculumData) return;
    const vSel = document.getElementById("curr-version-sel");
    vSel.innerHTML = (curriculumData.versions || [])
      .map((v) => `<option value="${esc(v.id)}" ${v.id === curriculumData.selected_version_id ? "selected" : ""}>${esc(v.version_label)} (${esc(v.senate_ref)})${v.is_active ? " · Aktif" : ""}</option>`)
      .join("");

    const q = (document.getElementById("cat-search").value || "").toLowerCase().trim();
    const tFilter = document.getElementById("cat-type-filter").value;
    const tbody = document.getElementById("catalog-tbody");
    const courses = (curriculumData.courses || []).filter((c) => {
      if (tFilter !== "all" && c.course_type !== tFilter) return false;
      if (q && !c.code.toLowerCase().includes(q) && !c.name.toLowerCase().includes(q)) return false;
      return true;
    });
    if (!courses.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-state">Filtreye uygun ders bulunamadı.</td></tr>`;
      return;
    }
    tbody.innerHTML = courses
      .map((c) => `
        <tr style="${c.is_active ? "" : "opacity:0.55;"}">
          <td class="mono"><strong>${esc(c.code)}</strong></td>
          <td>${esc(c.name)}</td>
          <td>${esc(c.semester)}. Yarıyıl</td>
          <td><span class="badge ${c.course_type === "Zorunlu" ? "badge-navy" : "badge-info"}">${esc(c.course_type)}</span></td>
          <td>${esc(c.theory)}+${esc(c.lab)}</td>
          <td>${esc(c.credit)}</td>
          <td><strong>${esc(c.ects)}</strong></td>
          <td>${c.is_active ? `<span class="badge badge-success">Aktif</span>` : `<span class="badge badge-muted">Pasif</span>`}</td>
          <td>
            <button type="button" class="btn btn-outline btn-sm" data-edit-cat="${esc(c.id)}">Düzenle</button>
          </td>
        </tr>
      `)
      .join("");
  }

  function renderRuleVersions() {
    const tbody = document.getElementById("rules-versions-tbody");
    const list = rulesData?.rule_versions || [];
    tbody.innerHTML = list
      .map((r) => `
        <tr>
          <td><span class="badge ${r.program_type === "CAP" ? "badge-navy" : "badge-gold"}">${esc(programLabel(r.program_type))}</span></td>
          <td><strong>v${esc(r.version_no)}</strong></td>
          <td>${esc(r.effective_date)}<div class="muted" style="font-size:11.5px;">${esc(r.senate_ref)}</div></td>
          <td style="font-size:12px;">${esc(r.article_ref)}</td>
          <td>${formatRulesHtml(r.rules)}</td>
          <td style="font-size:12px;">${esc(r.change_reason)}</td>
          <td>${r.is_active ? `<span class="badge badge-success">Aktif Sürüm</span>` : `<span class="badge badge-muted">Arşiv Sürümü</span>`}</td>
        </tr>
      `)
      .join("");
  }

  function renderStudentRuleChecks() {
    const tbody = document.getElementById("rules-checks-tbody");
    const checks = studentDetail?.rule_checks || [];
    if (!checks.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="empty-state">Bu öğrenci için yönerge kontrol kaydı bulunmamaktadır.</td></tr>`;
      return;
    }
    tbody.innerHTML = checks
      .map((c) => {
        const snap = c.rule_version_snapshot || {};
        return `
          <tr>
            <td class="mono">${esc(c.checked_at)}</td>
            <td>${esc(c.term)}</td>
            <td>
              <span class="badge badge-navy">v${esc(snap.version_no)}</span>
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

  function renderDocsTab() {
    if (!studentDetail) return;
    const reqBody = document.getElementById("coord-doc-reqs-tbody");
    const reqs = studentDetail.document_requests || [];
    reqBody.innerHTML = reqs.length
      ? reqs.map((r) => `
          <tr>
            <td><strong>${esc(docTypeLabel(r.doc_type))}</strong></td>
            <td><strong>${esc(r.title)}</strong><div class="muted" style="font-size:12px;">${esc(r.description)}</div></td>
            <td>${esc(r.due_date || "-")}</td>
            <td>${esc(r.requested_by)}</td>
            <td>${statusBadge(r.status)}</td>
          </tr>
        `).join("")
      : `<tr><td colspan="5" class="empty-state">Bu öğrenci için ek belge talebi bulunmamaktadır.</td></tr>`;

    const dBody = document.getElementById("coord-docs-tbody");
    const docs = (studentDetail.documents || []).filter((d) => d.doc_type !== "MESAJ_EKI");
    dBody.innerHTML = docs.length
      ? docs.map((d) => `
          <tr style="${d.is_latest ? "" : "opacity:0.7; background:#f8fafc;"}">
            <td><strong>${esc(docTypeLabel(d.doc_type))}</strong></td>
            <td>${esc(d.original_name)}</td>
            <td><span class="badge ${d.is_latest ? "badge-gold" : "badge-muted"}">v${esc(d.version_no)}${d.is_latest ? " · Güncel" : " · Arşiv"}</span></td>
            <td>${esc(d.term || "-")}</td>
            <td style="font-size:12px;">${esc(d.uploaded_by)}<div class="mono">${esc(d.created_at)}</div></td>
            <td>${statusBadge(d.status)}</td>
            <td style="font-size:12px;">${esc(d.review_note || "-")}</td>
            <td>
              <div class="toolbar-group">
                <a class="btn btn-outline btn-sm" href="/api/documents/${esc(d.id)}/download">İndir</a>
                ${d.is_latest && d.status !== "ONAYLI_KILITLI" && d.status !== "IPTAL_EDILDI" ? `<button type="button" class="btn btn-success btn-sm" data-doc-review="${esc(d.id)}" data-action="approve">Onayla &amp; Kilitle</button>` : ""}
                ${d.is_latest && d.status !== "ONAYLI_KILITLI" && d.status !== "IPTAL_EDILDI" ? `<button type="button" class="btn btn-warning btn-sm" data-doc-review="${esc(d.id)}" data-action="revision">Düzeltme</button>` : ""}
                ${d.is_latest && d.status !== "ONAYLI_KILITLI" && d.status !== "IPTAL_EDILDI" ? `<button type="button" class="btn btn-danger btn-sm" data-doc-review="${esc(d.id)}" data-action="reject">Reddet</button>` : ""}
                ${d.status === "ONAYLI_KILITLI" ? `<button type="button" class="btn btn-outline btn-sm" data-doc-review="${esc(d.id)}" data-action="cancel">Gerekçeli İptal</button>` : ""}
              </div>
            </td>
          </tr>
        `).join("")
      : `<tr><td colspan="8" class="empty-state">Bu öğrenciye ait belge bulunmamaktadır.</td></tr>`;
  }

  function renderMessagesTab() {
    if (!studentDetail) return;
    const box = document.getElementById("coord-chat-box");
    const msgs = studentDetail.messages || [];
    if (!msgs.length) {
      box.innerHTML = `<div class="empty-state">Bu öğrenci ile henüz yazışma yapılmamıştır.</div>`;
      return;
    }
    box.innerHTML = msgs
      .map((m) => {
        const out = m.sender_role === "coordinator";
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

  function renderDecisionsTab() {
    if (!studentDetail) return;
    const st = studentDetail.student;
    document.getElementById("coord-form01-link").href = `/print-form01.html?student_id=${encodeURIComponent(st.student_id)}`;

    // Program türüne aykırı karar seçeneğini devre dışı bırak
    const decSel = document.getElementById("dec-type");
    const gradOpt = decSel.querySelector('option[value="MEZUNIYET"]');
    const ydpOpt = decSel.querySelector('option[value="YANDAL_SERTIFIKASI"]');
    if (gradOpt) gradOpt.disabled = st.program_type !== "CAP";
    if (ydpOpt) ydpOpt.disabled = st.program_type !== "YDP";
    if ((st.program_type === "YDP" && decSel.value === "MEZUNIYET") || (st.program_type === "CAP" && decSel.value === "YANDAL_SERTIFIKASI")) {
      decSel.value = st.program_type === "CAP" ? "MEZUNIYET" : "YANDAL_SERTIFIKASI";
    }

    const warnBox = document.getElementById("dec-warnings-box");
    const warns = studentDetail.live_check?.warnings || [];
    warnBox.innerHTML = warns.length
      ? warns.map((w) => `<div class="alert alert-${esc(w.level)}"><strong>${esc(w.article)}:</strong> ${esc(w.message)}</div>`).join("")
      : `<div class="alert alert-UYGUN"><strong>Sistem Değerlendirmesi:</strong> Aktif yönerge kurallarına göre olumsuz uyarı yoktur.</div>`;

    const tbody = document.getElementById("coord-decisions-tbody");
    const decs = studentDetail.decisions || [];
    tbody.innerHTML = decs.length
      ? decs.map((d) => `
          <tr>
            <td class="mono"><strong>${esc(d.decision_no)}</strong></td>
            <td><strong>${esc(decisionLabel(d.decision_type))}</strong></td>
            <td>${esc(d.decision_date)}</td>
            <td>${esc(d.decided_by)}</td>
            <td>${statusBadge(d.status)}</td>
            <td>${esc(d.reason)}</td>
            <td>${d.status === "ONAYLANDI" ? `<button type="button" class="btn btn-outline btn-sm" data-cancel-decision="${esc(d.id)}">Gerekçeli İptal</button>` : "-"}</td>
          </tr>
        `).join("")
      : `<tr><td colspan="7" class="empty-state">Bu öğrenci için kaydedilmiş karar bulunmamaktadır.</td></tr>`;
  }

  async function loadAuditLogs() {
    const sid = document.getElementById("audit-student-filter").value;
    const act = (document.getElementById("audit-action-filter").value || "").trim().toLocaleLowerCase("tr-TR");
    const qs = new URLSearchParams();
    if (sid) qs.set("student_id", sid);
    qs.set("limit", "300");
    const data = await api(`/api/audit-logs?${qs.toString()}`);
    const tbody = document.getElementById("audit-tbody");
    const logs = (data.audit_logs || []).filter((l) => {
      if (!act) return true;
      const trLabel = actionLabel(l.action).toLocaleLowerCase("tr-TR");
      const rawAct = String(l.action || "").toLocaleLowerCase("tr-TR");
      const rsn = String(l.reason || "").toLocaleLowerCase("tr-TR");
      return trLabel.includes(act) || rawAct.includes(act) || rsn.includes(act);
    });
    tbody.innerHTML = logs.length
      ? logs.map((l) => `
          <tr>
            <td class="mono">${esc(l.created_at)}</td>
            <td><strong>${esc(l.actor_name)}</strong><div class="muted" style="font-size:11.5px;">${esc(roleLabel(l.actor_role))}</div></td>
            <td><span class="badge badge-navy">${esc(actionLabel(l.action))}</span></td>
            <td class="mono">${esc(l.student_id || "-")}</td>
            <td>${formatAuditObjectHtml(l.old_value)}</td>
            <td>${formatAuditObjectHtml(l.new_value)}</td>
            <td style="font-size:12px;">${esc(l.reason || "-")}</td>
          </tr>
        `).join("")
      : `<tr><td colspan="7" class="empty-state">İşlem geçmişi kaydı bulunamadı.</td></tr>`;
  }

  // ---- Olay Dinleyicileri ----
  document.getElementById("st-search").addEventListener("input", renderStudentsTable);
  document.getElementById("students-tbody").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-open-student]");
    if (!btn) return;
    await loadStudentDetail(btn.getAttribute("data-open-student"));
    document.querySelector('.tab-btn[data-tab="tracking"]').click();
  });

  ["track-student-sel", "rules-student-sel", "doc-student-sel", "msg-student-sel", "dec-student-sel"].forEach((id) => {
    document.getElementById(id).addEventListener("change", (ev) => loadStudentDetail(ev.target.value));
  });

  // Yeni öğrenci modalı
  document.getElementById("btn-open-add-student").addEventListener("click", () => {
    document.getElementById("add-student-form").reset();
    document.getElementById("modal-add-student").classList.add("open");
  });
  document.getElementById("add-student-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/students", {
        method: "POST",
        body: {
          student_id: document.getElementById("ns-id").value.trim(),
          full_name: document.getElementById("ns-name").value.trim(),
          program_type: document.getElementById("ns-program").value,
          major_dept: document.getElementById("ns-major").value.trim(),
          admission_term: document.getElementById("ns-term").value.trim(),
          major_gano: Number(document.getElementById("ns-gano").value),
          password: document.getElementById("ns-pass").value.trim(),
          notes: document.getElementById("ns-notes").value.trim(),
        },
      });
      document.getElementById("modal-add-student").classList.remove("open");
      showToast("Kabul edilen öğrenci sisteme kaydedildi.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // CSV toplu aktarım
  document.getElementById("btn-open-csv").addEventListener("click", () => document.getElementById("modal-csv").classList.add("open"));
  document.getElementById("csv-mode").addEventListener("change", (ev) => {
    document.getElementById("csv-text").value =
      ev.target.value === "students"
        ? "student_id,full_name,program_type,major_dept,admission_term,major_gano,password\n2024331055,Emre Aydın,CAP,Elektrik-Elektronik Mühendisliği,2026-2027 Güz,3.25,Slk!Cap2024#55"
        : "student_id,course_code,course_name,ects,term,letter_grade,slot_code\n2022331001,3301456,MOBİL PROGRAMLAMA,4,2025-2026 Bahar,BA,3301456";
  });
  document.getElementById("csv-file").addEventListener("change", async (ev) => {
    const f = ev.target.files[0];
    if (f) document.getElementById("csv-text").value = await f.text();
  });
  document.getElementById("csv-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      const res = await api("/api/import/csv", {
        method: "POST",
        body: {
          mode: document.getElementById("csv-mode").value,
          csv_text: document.getElementById("csv-text").value,
          reason: document.getElementById("csv-reason").value.trim(),
        },
      });
      document.getElementById("modal-csv").classList.remove("open");
      showToast(`CSV aktarımı tamamlandı: ${res.imported} kayıt eklendi, ${res.skipped.length} satır atlandı.`, "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Öğrenci anadal GANO / durum güncelleme
  document.getElementById("btn-open-edit-student").addEventListener("click", () => {
    if (!studentDetail) return;
    const st = studentDetail.student;
    document.getElementById("es-gano").value = st.major_gano;
    document.getElementById("es-drop").value = st.major_gano_drop_count;
    document.getElementById("es-nocourse").value = st.consecutive_no_course_terms;
    document.getElementById("es-lowminor").value = st.consecutive_low_minor_gano_terms;
    document.getElementById("es-grad").checked = Boolean(st.major_graduated);
    document.getElementById("es-reason").value = "";
    document.getElementById("modal-edit-student").classList.add("open");
  });
  document.getElementById("edit-student-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api(`/api/students/${encodeURIComponent(selectedStudentId)}`, {
        method: "PATCH",
        body: {
          major_gano: Number(document.getElementById("es-gano").value),
          major_gano_drop_count: Number(document.getElementById("es-drop").value),
          consecutive_no_course_terms: Number(document.getElementById("es-nocourse").value),
          consecutive_low_minor_gano_terms: Number(document.getElementById("es-lowminor").value),
          major_graduated: document.getElementById("es-grad").checked,
          reason: document.getElementById("es-reason").value.trim(),
        },
      });
      document.getElementById("modal-edit-student").classList.remove("open");
      showToast("Öğrenci bilgileri güncellendi ve yönerge kontrolü çalıştırıldı.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Koordinatör ders / muafiyet / geriye dönük ekleme
  document.getElementById("btn-open-coord-course").addEventListener("click", () => {
    document.getElementById("coord-course-form").reset();
    document.getElementById("cc-lock").checked = true;
    document.getElementById("modal-coord-course").classList.add("open");
  });
  document.getElementById("cc-slot").addEventListener("change", (ev) => {
    const opt = ev.target.selectedOptions[0];
    const code = opt?.getAttribute("data-code");
    const fn = opt?.getAttribute("data-fn");
    if (code) document.getElementById("cc-catalog").value = code;
    if (fn) document.getElementById("cc-footnote").value = fn;
  });
  document.getElementById("coord-course-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const catSel = document.getElementById("cc-catalog");
    const opt = catSel.selectedOptions[0];
    const grade = document.getElementById("cc-grade").value;
    try {
      await api(`/api/students/${encodeURIComponent(selectedStudentId)}/courses`, {
        method: "POST",
        body: {
          slot_code: document.getElementById("cc-slot").value || catSel.value,
          course_code: catSel.value,
          course_name: opt.getAttribute("data-name"),
          ects: Number(opt.getAttribute("data-ects")),
          term: document.getElementById("cc-term").value.trim(),
          letter_grade: grade,
          is_exemption: grade === "MUAF",
          exemption_footnote: document.getElementById("cc-footnote").value ? Number(document.getElementById("cc-footnote").value) : null,
          retroactive_lock: document.getElementById("cc-lock").checked,
          reason: document.getElementById("cc-reason").value.trim(),
        },
      });
      document.getElementById("modal-coord-course").classList.remove("open");
      showToast("Ders/muafiyet kaydı eklendi ve işlem geçmişine işlendi.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Ders inceleme butonları
  document.getElementById("track-attempts-tbody").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-course-review]");
    if (!btn) return;
    const id = btn.getAttribute("data-course-review");
    const action = btn.getAttribute("data-action");
    const submitCourseReview = async (reason) => {
      try {
        await api(`/api/courses/${encodeURIComponent(id)}/review`, {
          method: "PATCH",
          body: { action, reason: reason.trim() },
        });
        showToast("Ders inceleme kararı kaydedildi.", "success");
        await refreshAll();
      } catch (err) {
        showToast(err.message, "error");
      }
    };
    if (action === "approve") {
      await submitCourseReview("");
      return;
    }
    const titleMap = {
      revision: "Ders İçin Düzeltme İste",
      reject: "Ders Bildirimini Reddet",
      cancel: "Onaylı Dersi Gerekçeli İptal Et",
    };
    openReasonModal({
      title: titleMap[action] || "Ders İnceleme Gerekçesi",
      label: "Ders İnceleme Gerekçesi (Zorunlu) *",
      placeholder: "Örn: Transkriptteki harf notu ile uyuşmadığı için düzeltme istendi.",
      submitText: "Kaydet",
      onConfirm: submitCourseReview,
    });
  });

  // Müfredat ve katalog (tam düzenleme modalı ile)
  document.getElementById("curr-version-sel").addEventListener("change", async (ev) => {
    curriculumData = await api(`/api/curriculum?version_id=${encodeURIComponent(ev.target.value)}`);
    renderCurriculum();
  });
  document.getElementById("cat-search").addEventListener("input", renderCurriculum);
  document.getElementById("cat-type-filter").addEventListener("change", renderCurriculum);
  document.getElementById("btn-open-new-curr").addEventListener("click", () => document.getElementById("modal-new-curr").classList.add("open"));
  document.getElementById("new-curr-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/curriculum/versions", {
        method: "POST",
        body: {
          version_label: document.getElementById("nc-label").value.trim(),
          senate_ref: document.getElementById("nc-senate").value.trim(),
          notes: document.getElementById("nc-notes").value.trim(),
        },
      });
      document.getElementById("modal-new-curr").classList.remove("open");
      showToast("Yeni müfredat sürümü oluşturuldu.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
  document.getElementById("btn-open-add-cat").addEventListener("click", () => document.getElementById("modal-add-cat").classList.add("open"));
  document.getElementById("add-cat-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/curriculum/courses", {
        method: "POST",
        body: {
          curriculum_version_id: Number(document.getElementById("curr-version-sel").value),
          code: document.getElementById("ac-code").value.trim(),
          name: document.getElementById("ac-name").value.trim(),
          semester: Number(document.getElementById("ac-sem").value),
          course_type: document.getElementById("ac-type").value,
          ects: Number(document.getElementById("ac-ects").value),
          credit: Number(document.getElementById("ac-credit").value),
          reason: document.getElementById("ac-reason").value.trim(),
        },
      });
      document.getElementById("modal-add-cat").classList.remove("open");
      showToast("Ders kataloğa eklendi.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
  document.getElementById("catalog-tbody").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-edit-cat]");
    if (!btn) return;
    const cid = Number(btn.getAttribute("data-edit-cat"));
    const c = (curriculumData?.courses || []).find((x) => x.id === cid);
    if (!c) return;
    document.getElementById("ec-id").value = String(c.id);
    document.getElementById("ec-code").value = c.code;
    document.getElementById("ec-name").value = c.name;
    document.getElementById("ec-sem").value = c.semester;
    document.getElementById("ec-type").value = c.course_type;
    document.getElementById("ec-theory").value = c.theory;
    document.getElementById("ec-lab").value = c.lab;
    document.getElementById("ec-credit").value = c.credit;
    document.getElementById("ec-ects").value = c.ects;
    document.getElementById("ec-active").checked = Boolean(c.is_active);
    document.getElementById("ec-reason").value = "";
    document.getElementById("modal-edit-cat").classList.add("open");
  });
  document.getElementById("edit-cat-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const cid = document.getElementById("ec-id").value;
    try {
      await api(`/api/curriculum/courses/${encodeURIComponent(cid)}`, {
        method: "PATCH",
        body: {
          name: document.getElementById("ec-name").value.trim(),
          semester: Number(document.getElementById("ec-sem").value),
          course_type: document.getElementById("ec-type").value,
          theory: Number(document.getElementById("ec-theory").value),
          lab: Number(document.getElementById("ec-lab").value),
          credit: Number(document.getElementById("ec-credit").value),
          ects: Number(document.getElementById("ec-ects").value),
          is_active: document.getElementById("ec-active").checked,
          reason: document.getElementById("ec-reason").value.trim(),
        },
      });
      document.getElementById("modal-edit-cat").classList.remove("open");
      showToast("Katalog dersi güncellendi ve işlem geçmişine işlendi.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Sürümlü Yönerge kuralları (tüm alanlar aktif sürümden ön-doldurulur ve düzenlenebilir)
  function prefillRuleModal(ptype) {
    const isCap = ptype === "CAP";
    document.getElementById("nr-cap-fields").style.display = isCap ? "grid" : "none";
    document.getElementById("nr-ydp-fields").style.display = isCap ? "none" : "grid";
    const active = (rulesData?.rule_versions || []).find((r) => r.program_type === ptype && r.is_active);
    if (!active) return;
    document.getElementById("nr-article").value = active.article_ref || "";
    const rl = active.rules || {};
    if (isCap) {
      document.getElementById("nr-cap-grad").value = rl.grad_min_major_gano ?? 2.72;
      document.getElementById("nr-cap-drop1").value = rl.single_drop_major_gano ?? 2.50;
      document.getElementById("nr-cap-drop2").value = rl.second_drop_major_gano ?? 2.72;
      document.getElementById("nr-cap-ects").value = rl.protocol_total_ects ?? 135;
      document.getElementById("nr-cap-nocourse").value = rl.max_consecutive_no_course_terms ?? 2;
      document.getElementById("nr-cap-years").value = rl.max_study_years ?? 7;
      document.getElementById("nr-cap-reqgrad").checked = rl.require_major_graduation !== false;
    } else {
      document.getElementById("nr-ydp-major").value = rl.min_major_gano ?? 2.30;
      document.getElementById("nr-ydp-minor").value = rl.min_minor_gano ?? 2.00;
      document.getElementById("nr-ydp-ects").value = rl.min_ects ?? 30;
      document.getElementById("nr-ydp-courses").value = rl.min_courses ?? 6;
      document.getElementById("nr-ydp-nocourse").value = rl.max_consecutive_no_course_terms ?? 2;
      document.getElementById("nr-ydp-lowminor").value = rl.max_consecutive_low_minor_gano_terms ?? 2;
      document.getElementById("nr-ydp-extra").value = rl.extra_semesters_after_major ?? 2;
      document.getElementById("nr-ydp-reqgrad").checked = rl.require_major_graduation !== false;
    }
  }
  document.getElementById("btn-open-new-rule").addEventListener("click", () => {
    prefillRuleModal(document.getElementById("nr-program").value);
    document.getElementById("modal-new-rule").classList.add("open");
  });
  document.getElementById("nr-program").addEventListener("change", (ev) => prefillRuleModal(ev.target.value));
  document.getElementById("new-rule-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const ptype = document.getElementById("nr-program").value;
    const rulesObj =
      ptype === "CAP"
        ? {
            grad_min_major_gano: Number(document.getElementById("nr-cap-grad").value),
            single_drop_major_gano: Number(document.getElementById("nr-cap-drop1").value),
            second_drop_major_gano: Number(document.getElementById("nr-cap-drop2").value),
            protocol_total_ects: Number(document.getElementById("nr-cap-ects").value),
            max_consecutive_no_course_terms: Number(document.getElementById("nr-cap-nocourse").value),
            max_study_years: Number(document.getElementById("nr-cap-years").value),
            require_major_graduation: document.getElementById("nr-cap-reqgrad").checked,
          }
        : {
            min_major_gano: Number(document.getElementById("nr-ydp-major").value),
            min_minor_gano: Number(document.getElementById("nr-ydp-minor").value),
            min_ects: Number(document.getElementById("nr-ydp-ects").value),
            min_courses: Number(document.getElementById("nr-ydp-courses").value),
            max_consecutive_no_course_terms: Number(document.getElementById("nr-ydp-nocourse").value),
            max_consecutive_low_minor_gano_terms: Number(document.getElementById("nr-ydp-lowminor").value),
            extra_semesters_after_major: Number(document.getElementById("nr-ydp-extra").value),
            require_major_graduation: document.getElementById("nr-ydp-reqgrad").checked,
          };
    try {
      const res = await api("/api/rules", {
        method: "POST",
        body: {
          program_type: ptype,
          title: document.getElementById("nr-title").value.trim(),
          effective_date: document.getElementById("nr-date").value.trim(),
          senate_ref: document.getElementById("nr-senate").value.trim(),
          article_ref: document.getElementById("nr-article").value.trim(),
          change_reason: document.getElementById("nr-reason").value.trim(),
          rules: rulesObj,
        },
      });
      document.getElementById("modal-new-rule").classList.remove("open");
      showToast(`${programLabel(ptype)} yönergesi v${res.version_no} olarak kaydedildi. Eski kontrol kayıtları korundu.`, "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
  document.getElementById("btn-run-rule-check").addEventListener("click", async () => {
    if (!selectedStudentId) return;
    try {
      await api(`/api/students/${encodeURIComponent(selectedStudentId)}/rule-check`, {
        method: "POST",
        body: { term: document.getElementById("rules-check-term").value.trim() || "2026-2027 Güz" },
      });
      showToast("Aktif yönerge sürümü ile yeni kontrol kaydı oluşturuldu.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  // Belgeler ve talepler
  document.getElementById("btn-open-doc-req").addEventListener("click", () => document.getElementById("modal-doc-req").classList.add("open"));
  document.getElementById("doc-req-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api("/api/document-requests", {
        method: "POST",
        body: {
          student_id: selectedStudentId,
          doc_type: document.getElementById("dr-type").value,
          title: document.getElementById("dr-title").value.trim(),
          description: document.getElementById("dr-desc").value.trim(),
          due_date: document.getElementById("dr-due").value.trim(),
        },
      });
      document.getElementById("modal-doc-req").classList.remove("open");
      showToast("Ek belge talebi öğrenciye iletildi.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
  document.getElementById("btn-open-coord-upload").addEventListener("click", () => document.getElementById("modal-coord-upload").classList.add("open"));
  document.getElementById("coord-upload-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = document.getElementById("cu-file").files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    fd.append("student_id", selectedStudentId);
    fd.append("doc_type", document.getElementById("cu-type").value);
    fd.append("term", document.getElementById("cu-term").value.trim());
    fd.append("note", document.getElementById("cu-note").value.trim());
    try {
      await api("/api/documents/upload", { method: "POST", body: fd });
      document.getElementById("modal-coord-upload").classList.remove("open");
      showToast("Belge yüklendi ve arşivlendi.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
  document.getElementById("coord-docs-tbody").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-doc-review]");
    if (!btn) return;
    const id = btn.getAttribute("data-doc-review");
    const action = btn.getAttribute("data-action");
    const submitDocReview = async (note) => {
      try {
        await api(`/api/documents/${encodeURIComponent(id)}/review`, { method: "PATCH", body: { action, note: note.trim() } });
        showToast("Belge inceleme durumu güncellendi.", "success");
        await refreshAll();
      } catch (err) {
        showToast(err.message, "error");
      }
    };
    if (action === "approve") {
      await submitDocReview("");
      return;
    }
    const titleMap = {
      revision: "Belge İçin Düzeltme İste",
      reject: "Belgeyi Reddet",
      cancel: "Onaylı Belgeyi Gerekçeli İptal Et",
    };
    openReasonModal({
      title: titleMap[action] || "Belge İnceleme Gerekçesi",
      label: "Belge İnceleme / İptal Gerekçesi (Zorunlu) *",
      placeholder: "Örn: E-Devlet doğrulama barkodu okunamadığı için yeni sürüm yükleyiniz.",
      submitText: "Kaydet",
      onConfirm: submitDocReview,
    });
  });

  // Mesajlaşma
  document.getElementById("coord-chat-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const bodyEl = document.getElementById("coord-chat-body");
    const fileEl = document.getElementById("coord-chat-file");
    const text = bodyEl.value.trim();
    if (!text && !fileEl.files.length) return;
    try {
      let attId = null;
      if (fileEl.files.length) {
        const fd = new FormData();
        fd.append("file", fileEl.files[0]);
        fd.append("student_id", selectedStudentId);
        fd.append("doc_type", "MESAJ_EKI");
        const up = await api("/api/documents/upload", { method: "POST", body: fd });
        attId = up.document.id;
      }
      await api(`/api/students/${encodeURIComponent(selectedStudentId)}/messages`, {
        method: "POST",
        body: { body: text, attachment_doc_id: attId },
      });
      bodyEl.value = "";
      fileEl.value = "";
      showToast("Mesaj öğrenciye iletildi.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
  document.addEventListener("tab-changed", async (ev) => {
    if (ev.detail.tab === "messages" && selectedStudentId) {
      try {
        await api(`/api/students/${encodeURIComponent(selectedStudentId)}/messages/read`, { method: "POST" });
        await refreshAll();
      } catch {}
    }
  });

  // Kararlar
  document.getElementById("decision-form").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try {
      await api(`/api/students/${encodeURIComponent(selectedStudentId)}/decisions`, {
        method: "POST",
        body: {
          decision_type: document.getElementById("dec-type").value,
          decision_no: document.getElementById("dec-no").value.trim(),
          reason: document.getElementById("dec-reason").value.trim(),
        },
      });
      document.getElementById("decision-form").reset();
      showToast("Karar kaydedildi ve işlem geçmişine işlendi.", "success");
      await refreshAll();
    } catch (err) {
      showToast(err.message, "error");
    }
  });
  document.getElementById("coord-decisions-tbody").addEventListener("click", (ev) => {
    const btn = ev.target.closest("[data-cancel-decision]");
    if (!btn) return;
    const decId = btn.getAttribute("data-cancel-decision");
    openReasonModal({
      title: "Kararı Gerekçeli İptal Et",
      label: "Karar İptal Gerekçesi (Zorunlu) *",
      placeholder: "Örn: Yönetim kurulu kararıyla düzeltme yapıldığından önceki karar iptal edildi.",
      submitText: "Kararı İptal Et",
      onConfirm: async (reason) => {
        try {
          await api(`/api/decisions/${encodeURIComponent(decId)}/cancel`, {
            method: "PATCH",
            body: { reason },
          });
          showToast("Karar gerekçeli olarak iptal edildi.", "success");
          await refreshAll();
        } catch (err) {
          showToast(err.message, "error");
        }
      },
    });
  });

  // Audit filtreleri
  document.getElementById("btn-refresh-audit").addEventListener("click", loadAuditLogs);
  document.getElementById("audit-student-filter").addEventListener("change", loadAuditLogs);
  document.getElementById("audit-action-filter").addEventListener("input", loadAuditLogs);

  connectEvents({
    onStateChange: () => refreshAll(),
    onNewMessage: (ev) => {
      if (ev.sender_role === "student") {
        showToast(`${ev.sender_name} yeni mesaj gönderdi: ${ev.preview || ""}`, "warning", 6000);
      }
      refreshAll();
    },
  });

  await refreshAll();
});
