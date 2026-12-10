/* 登录页：两种方式（用户名密码 / 访问码），成功后跳到目标页。 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const state = { busy: false };
  /* 登录页在 /<访问码>/login，因此默认回到 /<访问码>/；
     直接打开登录页（没带 next）时，跳 "/" 会被服务端 404。 */
  const baseDir = location.pathname.replace(/[^/]*$/, "") || "/";
  const nextUrl = (() => {
    try {
      const next = new URLSearchParams(location.search).get("next") || "";
      // 只允许站内相对路径，避免被拿来当跳板
      if (next.startsWith("/") && !next.startsWith("//")) return next;
    } catch { /* 忽略 */ }
    return baseDir;
  })();

  function showError(message) {
    const el = $("#login-err");
    if (el) el.textContent = message || "";
  }

  async function submit() {
    if (state.busy) return;
    const btn = $("#login-submit");
    const payload = {
      username: ($("#login-user").value || "").trim(),
      password: $("#login-pass").value || "",
    };
    if (!payload.username) { showError("请输入用户名"); $("#login-user").focus(); return; }
    if (!payload.password) { showError("请输入密码"); $("#login-pass").focus(); return; }

    state.busy = true;
    btn.disabled = true;
    btn.textContent = "验证中…";
    try {
      const resp = await fetch("api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(payload),
      });
      const data = await resp.json().catch(() => ({}));
      if (!data.ok) {
        showError(data.error || "登录失败");
        if (resp.status === 429) btn.disabled = true;
        return;
      }
      location.replace(nextUrl);
    } catch (exc) {
      showError("连接失败：" + exc);
    } finally {
      state.busy = false;
      btn.disabled = false;
      btn.textContent = "登录";
    }
  }

  function bindEye() {
    const eye = $("#login-eye");
    const input = $("#login-pass");
    if (!eye || !input) return;
    eye.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      eye.classList.toggle("on", show);
      const label = show ? "隐藏密码" : "显示密码";
      eye.setAttribute("aria-label", label);
      eye.setAttribute("title", label);
      const pos = input.value.length;
      input.focus();
      try { input.setSelectionRange(pos, pos); } catch { /* 忽略 */ }
    });
  }

  function bind() {
    bindEye();
    $("#login-submit").addEventListener("click", submit);
    document.addEventListener("keydown", (ev) => { if (ev.key === "Enter") submit(); });
    $("#login-user").focus();
  }

  document.addEventListener("DOMContentLoaded", bind);
})();
