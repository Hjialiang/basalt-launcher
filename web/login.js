/* 登录页：两种方式（用户名密码 / 访问码），成功后跳到目标页。 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const state = { busy: false };
  /* 登录页在 /<访问码>/login，因此默认回到 /<访问码>/；
     直接打开登录页（没带 next）时，跳 "/" 会被服务端 404。 */
  const baseDir = location.pathname.replace(/[^/]*$/, "") || "/";
  /* 只认「当前访问码」下的站内路径：next 可能是旧标签页/书签里遗留的地址，
     带的是过期的访问码，登录后跳过去就是 404。 */
  const inScope = (path) =>
    typeof path === "string" && path.startsWith("/")
    && !path.startsWith("//") && path.startsWith(baseDir);
  const nextUrl = (() => {
    try {
      const next = new URLSearchParams(location.search).get("next") || "";
      if (inScope(next)) return next;
      if (next) console.warn("login: ignoring out-of-scope next:", next);
    } catch { /* 忽略 */ }
    return baseDir;
  })();

  function showError(message) {
    const el = $("#login-err");
    if (el) el.textContent = message || "";
  }

  /** 登录成功后跳转：先探一下目标能不能打开，打不开就退回访问码根目录。
      这样即使 next 指向一个已经不存在的页面，也不会把用户带到 404。 */
  async function goAfterLogin() {
    const seen = new Set();
    const candidates = [nextUrl, baseDir].filter((u) => u && !seen.has(u) && seen.add(u));
    for (const url of candidates) {
      try {
        const resp = await fetch(url, { credentials: "same-origin", redirect: "follow" });
        const path = new URL(resp.url).pathname;
        if (resp.ok && !/\/login(\.html)?$/.test(path)) {
          location.replace(url);
          return;
        }
      } catch { /* 试下一个 */ }
    }
    showError("登录成功，但页面地址已过期：请用当前的访问码链接重新打开");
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
      await goAfterLogin();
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

  async function showVersion() {
    try {
      const resp = await fetch("api/session", { cache: "no-store" });
      const data = await resp.json();
      const el = document.getElementById("login-ver");
      if (el && data.launcher_version) el.textContent = "Basalt 启动器 v" + data.launcher_version;
    } catch (e) { /* 忽略 */ }
  }

  document.addEventListener("DOMContentLoaded", () => { bind(); showVersion(); });
})();
