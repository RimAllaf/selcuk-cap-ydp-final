/* Resmi FORM01 Yazdırma Sayfası */
document.addEventListener("DOMContentLoaded", async () => {
  const { api, esc, requireSession } = window.CapApp;
  const me = await requireSession();
  if (!me) return;

  const qs = new URLSearchParams(window.location.search);
  const sid = me.role === "student" ? me.student_id : (qs.get("student_id") || "");
  if (!sid) {
    document.body.innerHTML = "<p style='padding:24px;'>Öğrenci numarası belirtilmedi.</p>";
    return;
  }

  let data;
  try {
    data = await api(`/api/students/${encodeURIComponent(sid)}`);
  } catch (err) {
    document.body.innerHTML = `<div style="max-width:520px;margin:40px auto;background:#fff;padding:24px;border-radius:10px;border-top:4px solid #b91c1c;font-family:'Segoe UI',sans-serif;">
      <h2 style="margin:0 0 8px;color:#0b2545;">FORM01 Yüklenemedi</h2>
      <p style="margin:0;color:#475569;">${esc(err.message || "Öğrenci bilgisine erişilemedi.")}</p>
    </div>`;
    return;
  }
  const st = data.student;
  const attempts = (data.attempts || []).filter((a) => a.status !== "IPTAL_EDILDI" && a.status !== "REDDEDILDI");

  const isCap = st.program_type === "CAP";
  document.getElementById("form-title").textContent = isCap
    ? "ÇİFT ANADAL DERS KAYIT FORMU (FORM01)"
    : "YAN DAL DERS KAYIT FORMU";
  document.getElementById("f-prog-head").textContent = isCap ? "ÇİFT ANADAL" : "YAN DAL";
  document.getElementById("f-coord-label").textContent = isCap ? "Çift Anadal Koordinatörü" : "Yan Dal Koordinatörü";

  document.getElementById("f-sid").textContent = st.student_id;
  document.getElementById("f-name").textContent = st.full_name;
  document.getElementById("f-mfak").textContent = st.major_faculty;
  document.getElementById("f-mdept").textContent = st.major_dept;
  document.getElementById("f-tfak").textContent = st.target_faculty;
  document.getElementById("f-tdept").textContent = st.target_dept;
  document.getElementById("f-date").textContent = new Date().toLocaleDateString("tr-TR");

  const terms = Array.from(new Set(attempts.map((a) => a.term)));
  const termSel = document.getElementById("term-filter");
  termSel.innerHTML = `<option value="ALL">Tüm Dönemler</option>` +
    terms.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  if (terms.length) termSel.value = terms[terms.length - 1];

  function renderTable() {
    const sel = termSel.value;
    document.getElementById("f-term").textContent = sel === "ALL" ? "Tüm Kayıtlı Dönemler" : sel;
    const rows = sel === "ALL" ? attempts : attempts.filter((a) => a.term === sel);
    const tbody = document.getElementById("f-courses-body");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align:center; padding:18px;">Seçilen dönem için ders kaydı bulunmamaktadır.</td></tr>`;
      document.getElementById("f-total-ects").textContent = "0";
      document.getElementById("f-summary-note").textContent = "";
      return;
    }
    let total = 0;
    tbody.innerHTML = rows
      .map((a) => {
        total += Number(a.ects || 0);
        const statusMap = {
          ONAYLI_KILITLI: "Onaylı",
          ONAY_BEKLIYOR: "Onay Bekliyor",
          DUZELTME_ISTENDI: "Düzeltme İstendi",
        };
        return `
          <tr>
            <td><strong>${esc(a.course_code)}</strong></td>
            <td>${esc(a.ects)}</td>
            <td>${esc(a.course_name)}${a.is_exemption ? " (Muaf)" : ""}</td>
            <td>${esc(a.attempt_no)}.</td>
            <td>${esc(statusMap[a.status] || "Onay Bekliyor")}</td>
          </tr>
        `;
      })
      .join("");
    document.getElementById("f-total-ects").textContent = String(total);
    document.getElementById("f-summary-note").textContent =
      `Anadal GANO: ${Number(st.major_gano).toFixed(2)} · Toplam Tamamlanan: ${data.summary.completed_ects}/${data.summary.required_ects} AKTS`;
  }

  termSel.addEventListener("change", renderTable);
  document.getElementById("btn-print").addEventListener("click", () => window.print());
  renderTable();
});
