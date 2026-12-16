// 登入頁：先拿 double-submit CSRF token，再送密碼。網址一律相對（後台掛在 /admin/ 底下）。
(function () {
  "use strict";
  const form = document.getElementById("loginForm");
  const input = document.getElementById("password");
  const btn = document.getElementById("loginBtn");
  const err = document.getElementById("loginError");
  let csrf = "";

  function showError(text) {
    err.textContent = text;
    err.hidden = !text;
  }

  async function getCsrf() {
    const res = await fetch("api/v1/login-csrf", { credentials: "same-origin", cache: "no-store" });
    csrf = (await res.json()).csrf || "";
  }

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    showError("");
    btn.disabled = true;
    try {
      if (!csrf) await getCsrf();
      const res = await fetch("api/v1/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify({ password: input.value }),
      });
      if (res.ok) {
        input.value = "";
        location.replace("./");
        return;
      }
      const body = await res.json().catch(() => ({}));
      if (res.status === 403) csrf = "";      // token 失效：下次重拿
      showError(body.detail || `登入失敗（HTTP ${res.status}）`);
      input.select();
    } catch (e) {
      showError("連不到伺服器，請稍後再試。");
    } finally {
      btn.disabled = false;
    }
  });

  getCsrf().catch(() => {});
})();
