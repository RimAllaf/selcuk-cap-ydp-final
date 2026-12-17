/* Giriş sayfası denetleyicisi */
document.addEventListener("DOMContentLoaded", () => {
  const form = document.getElementById("login-form");
  const errBox = document.getElementById("login-error");
  const btn = document.getElementById("btn-login");
  const userInput = document.getElementById("username");
  const passInput = document.getElementById("password");

  function showErr(msg) {
    errBox.textContent = msg;
    errBox.style.display = "block";
  }

  function hideErr() {
    errBox.style.display = "none";
    errBox.textContent = "";
  }

  userInput.addEventListener("input", hideErr);
  passInput.addEventListener("input", hideErr);

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    hideErr();
    const username = userInput.value.trim();
    const password = passInput.value;

    if (!username || !password) {
      showErr("Lütfen kullanıcı adı ve şifre alanlarını doldurunuz.");
      return;
    }

    btn.disabled = true;
    btn.textContent = "Doğrulanıyor...";
    try {
      const res = await window.CapApp.api("/api/login", {
        method: "POST",
        body: { username, password },
      });
      window.location.href = res.redirect || "/index.html";
    } catch (err) {
      showErr(err.message || "Giriş sırasında bir hata oluştu.");
    } finally {
      btn.disabled = false;
      btn.textContent = "Giriş Yap";
    }
  });
});
