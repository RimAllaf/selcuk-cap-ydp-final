/* Bölüm Başkanı Salt-Okunur İzleme Paneli Denetleyicisi */
document.addEventListener("DOMContentLoaded", async () => {
  const {
    api, esc, requireSession, logout, connectEvents, statusBadge, docTypeLabel,
    decisionLabel, programLabel, roleLabel, slotLabel, actionLabel, formatRulesHtml,
    formatAuditObjectHtml, formatWarningsHtml, initTabs,
  } = window.CapApp;

  const me = await requireSession("chair");
  if (!me) return;

  document.getElementById("hdr-user-name").textContent = me.full_name;
  document.getElementById("btn-logout").addEventListener("click", logout);
  initTabs();

  let overview = null;
  let selectedStudentId = "";

  async function refreshAll() {
    const [ov, rules] = await Promise.all([api("/api/overview"), api("/api/rules")]);
    overview = ov;
    if (!selectedStudentId && ov.students.length) selectedStudentId = ov.students[0].student_id;

    const s = ov.stats;
    document.getElementById("ch-kpi-total").textContent = String(s.total_students);
    document.getElementById("ch-kpi-split").textContent = `${s.cap_students} / ${s.ydp_students}`;
    document.getElementById("ch-kpi-pending").textContent = `${s.pending_courses} / ${s.pending_docs}`;
    document.getElementById("ch-kpi-critical").textContent = String(s.critical_warnings);

    renderStudents();
    populateSelectors();
    renderRules(rules.rule_versions || []);
    if (selectedStudentId) await loadDossier(selectedStudentId);
    await loadAudit();
  }

  function renderStudents() {
    const q = (document.getElementById("ch-search").value || "").toLowerCase().trim();
    const tbody = document.getElementById("ch-students-tbody");
    const list = (overview.students || []).filter((s) => {
      if (!q) return true;
      return s.student_id.toLowerCase().includes(q) || s.full_name.toLowerCase().includes(q) || s.major_dept.toLowerCase().includes(q);
    });
    tbody.innerHTML = list.length
      ? list.map((s) => `
          <tr>
            <td class="mono"><strong>${esc(s.student_id)}</strong></td>
            <td><strong>${esc(s.full_name)}</strong></td>
            <td><span class="badge ${s.program_type === "CAP" ? "badge-navy" : "badge-gold"}">${esc(programLabel(s.program_type))}</span></td>
            <td>${esc(s.major_dept)}</td>
            <td><strong>${Number(s.major_gano).toFixed(2)}</strong> / ${Number(s.program_gano).toFixed(2)}</td>
            <td><strong>${esc(s.completed_ects)} / ${esc(s.required_ects)} AKTS</strong> (%${esc(s.progress_pct)})</td>
            <td>${statusBadge(s.overall_status)}</td>
            <td>${statusBadge(s.status)}</td>
            <td><button type="button" class="btn btn-outline btn-sm" data-view-dossier="${esc(s.student_id)}">Dosyayı İncele</button></td>
          </tr>
        `).join("")
      : `<tr><td colspan="9" class="empty-state">Kayıtlı öğrenci bulunamadı.</td></tr>`;
  }

  function populateSelectors() {
    const opts = (overview.students || [])
      .map((s) => `<option value="${esc(s.student_id)}">${esc(s.student_id)} · ${esc(s.full_name)} (${esc(programLabel(s.program_type))})</option>`)
      .join("");
    const sel = document.getElementById("ch-student-sel");
    sel.innerHTML = opts;
    if (selectedStudentId) sel.value = selectedStudentId;

    const aSel = document.getElementById("ch-audit-student");
    const prev = aSel.value;
    aSel.innerHTML = `<option value="">Tüm Öğrenciler</option>` + opts;
    aSel.value = prev;
  }

  async function loadDossier(sid) {
    selectedStudentId = sid;
    document.getElementById("ch-student-sel").value = sid;
    document.getElementById("ch-form01-link").href = `/print-form01.html?student_id=${encodeURIComponent(sid)}`;

    const d = await api(`/api/students/${encodeURIComponent(sid)}`);
    const st = d.student;
    const sum = d.summary;

    document.getElementById("ch-student-summary").innerHTML = `
      <div class="alert alert-info">
        <strong>${esc(st.full_name)} (${esc(st.student_id)})</strong> · ${esc(programLabel(st.program_type))} · Anadal: ${esc(st.major_dept)} ·
        AKTS: <strong>${esc(sum.completed_ects)} / ${esc(sum.required_ects)}</strong> ·
        Anadal GANO: <strong>${Number(st.major_gano).toFixed(2)}</strong> · Program GANO: <strong>${Number(sum.program_gano).toFixed(2)}</strong>
      </div>
    `;

    const attBody = document.getElementById("ch-attempts-tbody");
    attBody.innerHTML = (d.attempts || []).length
      ? d.attempts.map((a) => `
          <tr>
            <td class="mono"><strong>${esc(a.course_code)}</strong></td>
            <td>${esc(a.course_name)}${a.is_exemption ? ` <span class="badge badge-gold">Dipnot ${esc(a.exemption_footnote || "")} Muaf</span>` : ""}</td>
            <td>${esc(a.term)}</td>
            <td>${esc(a.attempt_no)}. Deneme</td>
            <td>${esc(a.ects)}</td>
            <td><strong>${esc(a.letter_grade)}</strong></td>
            <td>${statusBadge(a.status)}</td>
            <td style="font-size:12px;">${esc(a.reason || "-")}${a.reviewed_by ? ` (${esc(a.reviewed_by)})` : ""}</td>
          </tr>
        `).join("")
      : `<tr><td colspan="8" class="empty-state">Ders kaydı bulunmamaktadır.</td></tr>`;

    const protoBody = document.getElementById("ch-protocol-tbody");
    const completedKeys = new Set(sum.completed_keys || []);
    const pItems = d.protocol_items || [];
    const isYdp = st.program_type === "YDP";
    const ydpDone = isYdp && Number(sum.completed_ects) >= Number(sum.required_ects) && Number(sum.remaining_courses) === 0;
    const remainLabel = isYdp ? (ydpDone ? "İsteğe Bağlı (Havuz)" : "Havuzda (Seçilebilir)") : "Kalan";
    if (protoBody) {
      protoBody.innerHTML = pItems.length
        ? pItems.map((p) => {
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
          }).join("")
        : `<tr><td colspan="6" class="empty-state">Protokol ders listesi tanımlı değil.</td></tr>`;
    }

    const reqBody = document.getElementById("ch-doc-reqs-tbody");
    const docReqs = d.document_requests || [];
    if (reqBody) {
      reqBody.innerHTML = docReqs.length
        ? docReqs.map((r) => `
            <tr>
              <td><strong>${esc(docTypeLabel(r.doc_type))}</strong></td>
              <td><strong>${esc(r.title)}</strong><div class="muted" style="font-size:12px;">${esc(r.description)}</div></td>
              <td>${esc(r.due_date || "-")}</td>
              <td>${esc(r.requested_by)}</td>
              <td>${statusBadge(r.status)}</td>
            </tr>
          `).join("")
        : `<tr><td colspan="5" class="empty-state">Ek belge talebi bulunmamaktadır.</td></tr>`;
    }

    const docBody = document.getElementById("ch-docs-tbody");
    const docs = (d.documents || []).filter((x) => x.doc_type !== "MESAJ_EKI");
    docBody.innerHTML = docs.length
      ? docs.map((x) => `
          <tr>
            <td><strong>${esc(docTypeLabel(x.doc_type))}</strong></td>
            <td>${esc(x.original_name)}</td>
            <td><span class="badge ${x.is_latest ? "badge-gold" : "badge-muted"}">v${esc(x.version_no)}${x.is_latest ? " · Güncel" : " · Arşiv"}</span></td>
            <td class="mono">${esc(x.created_at)}</td>
            <td>${statusBadge(x.status)}</td>
            <td style="font-size:12px;">${esc(x.review_note || "-")}</td>
            <td><a class="btn btn-outline btn-sm" href="/api/documents/${esc(x.id)}/download">İndir</a></td>
          </tr>
        `).join("")
      : `<tr><td colspan="7" class="empty-state">Belge bulunmamaktadır.</td></tr>`;

    const chatBox = document.getElementById("ch-chat-box");
    const msgs = d.messages || [];
    chatBox.innerHTML = msgs.length
      ? msgs.map((m) => `
          <div class="chat-msg ${m.sender_role === "coordinator" ? "outgoing" : ""}">
            <div><strong>${esc(m.sender_name)}</strong> (${esc(roleLabel(m.sender_role))})</div>
            <div>${esc(m.body)}</div>
            ${m.attachment_doc_id ? `<div class="mt-2"><a href="/api/documents/${esc(m.attachment_doc_id)}/download">Ek Belge: ${esc(m.attachment_name || "İndir")}</a></div>` : ""}
            <div class="chat-meta">${esc(m.created_at)}</div>
          </div>
        `).join("")
      : `<div class="empty-state">Yazışma kaydı bulunmamaktadır.</div>`;

    const chkBody = document.getElementById("ch-checks-tbody");
    chkBody.innerHTML = (d.rule_checks || []).length
      ? d.rule_checks.map((c) => `
          <tr>
            <td class="mono">${esc(c.checked_at)}</td>
            <td>${esc(c.term)}</td>
            <td>
              <span class="badge badge-navy">v${esc(c.rule_version_snapshot?.version_no)}</span>
              <div class="mt-2">${formatRulesHtml(c.rule_version_snapshot?.rules)}</div>
            </td>
            <td>${Number(c.major_gano).toFixed(2)} / ${Number(c.program_gano).toFixed(2)}</td>
            <td>${statusBadge(c.overall_status)}</td>
            <td>${formatWarningsHtml(c.warnings)}</td>
          </tr>
        `).join("")
      : `<tr><td colspan="6" class="empty-state">Yönerge kontrolü bulunmamaktadır.</td></tr>`;

    const decBody = document.getElementById("ch-decisions-tbody");
    decBody.innerHTML = (d.decisions || []).length
      ? d.decisions.map((x) => `
          <tr>
            <td class="mono"><strong>${esc(x.decision_no)}</strong></td>
            <td><strong>${esc(decisionLabel(x.decision_type))}</strong></td>
            <td>${esc(x.decision_date)}</td>
            <td>${esc(x.decided_by)}</td>
            <td>${statusBadge(x.status)}</td>
            <td>${esc(x.reason)}</td>
          </tr>
        `).join("")
      : `<tr><td colspan="6" class="empty-state">Kayıtlı karar bulunmamaktadır.</td></tr>`;
  }

  function renderRules(list) {
    document.getElementById("ch-rules-tbody").innerHTML = list
      .map((r) => `
        <tr>
          <td><span class="badge ${r.program_type === "CAP" ? "badge-navy" : "badge-gold"}">${esc(programLabel(r.program_type))}</span></td>
          <td><strong>v${esc(r.version_no)}</strong></td>
          <td>${esc(r.effective_date)}<div class="muted" style="font-size:11.5px;">${esc(r.senate_ref)}</div></td>
          <td style="font-size:12px;">${esc(r.article_ref)}</td>
          <td>${formatRulesHtml(r.rules)}</td>
          <td style="font-size:12px;">${esc(r.change_reason)}</td>
          <td>${r.is_active ? `<span class="badge badge-success">Aktif</span>` : `<span class="badge badge-muted">Arşiv</span>`}</td>
        </tr>
      `)
      .join("");
  }

  async function loadAudit() {
    const sid = document.getElementById("ch-audit-student").value;
    const act = (document.getElementById("ch-audit-action").value || "").trim().toLocaleLowerCase("tr-TR");
    const qs = new URLSearchParams();
    if (sid) qs.set("student_id", sid);
    qs.set("limit", "300");
    const data = await api(`/api/audit-logs?${qs.toString()}`);
    const logs = (data.audit_logs || []).filter((l) => {
      if (!act) return true;
      const trLabel = actionLabel(l.action).toLocaleLowerCase("tr-TR");
      const rawAct = String(l.action || "").toLocaleLowerCase("tr-TR");
      const rsn = String(l.reason || "").toLocaleLowerCase("tr-TR");
      return trLabel.includes(act) || rawAct.includes(act) || rsn.includes(act);
    });
    document.getElementById("ch-audit-tbody").innerHTML = logs.length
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
      : `<tr><td colspan="7" class="empty-state">Denetim izi kaydı bulunamadı.</td></tr>`;
  }

  document.getElementById("ch-search").addEventListener("input", renderStudents);
  document.getElementById("ch-students-tbody").addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-view-dossier]");
    if (!btn) return;
    await loadDossier(btn.getAttribute("data-view-dossier"));
    document.querySelector('.tab-btn[data-tab="dossier"]').click();
  });
  document.getElementById("ch-student-sel").addEventListener("change", (ev) => loadDossier(ev.target.value));
  document.getElementById("ch-btn-refresh-audit").addEventListener("click", loadAudit);
  document.getElementById("ch-audit-student").addEventListener("change", loadAudit);
  document.getElementById("ch-audit-action").addEventListener("input", loadAudit);

  connectEvents({ onStateChange: () => refreshAll(), onNewMessage: () => refreshAll() });
  await refreshAll();
});
