/* Basalt 启动器 · 前端 */
(() => {
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));
  /** 读当前主题的 CSS 变量，供 canvas 画图用 */
  function cssVar(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  const store = {
    settings: {},
    engine: null,
    machine: null,
    models: [],
    engines: {},
    detect: null,
    logLines: [],
    logCursor: 0,
    page: "overview",
    gpuPickerSig: "",
    lastPing: 0,
    chat: { messages: [], decode: [], last: null, busy: false },
  };

  const PAGE_TITLES = { overview: "概览", engines: "引擎管理", models: "模型管理", run: "运行", chat: "对话测试", monitor: "监测", settings: "设置" };

  /* ---------------- 基础 ---------------- */
  /** 绑定事件；元素不存在时安静跳过，避免一个缺失把后面所有绑定拖死。 */
  function on(selector, event, handler) {
    const el = $(selector);
    if (el) el.addEventListener(event, handler);
    return el;
  }

  /** 复制文本：Clipboard API → execCommand → 选中后提示手动复制 */
  async function copyText(text, okMessage, sourceEl) {
    const msg = okMessage || "已复制";
    const value = String(text || "");
    if (!value || value.includes("未设置") || value.startsWith("（")) {
      toast("没有可复制的内容", true);
      return false;
    }
    // 本机界面：让启动器直接写 Windows 剪贴板，绕开浏览器权限
    try {
      const res = await api("/api/clipboard", { text: value });
      if (res && res.ok) {
        toast(msg);
        return true;
      }
    } catch (e) { /* 远端或失败，继续 */ }
    try {
      if (navigator.clipboard && window.isSecureContext) {
        window.focus();
        await navigator.clipboard.writeText(value);
        toast(msg);
        return true;
      }
    } catch (e) { /* 走退路 */ }
    try {
      const ta = document.createElement("textarea");
      ta.value = value;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-1000px";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, value.length);
      const ok = document.execCommand("copy");
      ta.remove();
      if (ok) {
        toast(msg);
        return true;
      }
    } catch (e) { /* 继续 */ }
    if (sourceEl) {
      try {
        if (sourceEl.select) {
          sourceEl.focus();
          sourceEl.select();
        } else {
          const range = document.createRange();
          range.selectNodeContents(sourceEl);
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
        }
      } catch (e) { /* 忽略 */ }
    }
    toast("浏览器拦住了自动复制，已选中文本，按 Ctrl+C 复制", true);
    return false;
  }

  async function api(path, body) {
    const headers = {};
    const opts = { headers, credentials: "same-origin" };
    const url = String(path).replace(/^\/+/, "");   // 走相对路径：支持 /<访问码>/ 前缀
    if (body !== undefined) {
      opts.method = "POST";
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(url, opts);
    if (resp.status === 401) {
      let data = {};
      try { data = await resp.json(); } catch { /* 忽略 */ }
      // 页面本身会被服务端挡住，这里只兜底会话过期的情况
      if (data.auth_required && !location.pathname.endsWith("/login")) {
        const next = encodeURIComponent(location.pathname + location.search);
        location.replace("login?next=" + next);
      }
      return { ok: false, auth: true, error: data.error || "需要登录" };
    }
    let data = {};
    try { data = await resp.json(); } catch { /* 空响应 */ }
    return data;
  }

  let toastTimer = null;
  function toast(message, bad = false) {
    const el = $("#toast");
    el.textContent = message;
    el.classList.toggle("bad", !!bad);
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function fmtBytes(n) {
    if (!n) return "—";
    const g = n / 1024 ** 3;
    if (g >= 1) return g.toFixed(2) + " GiB";
    return (n / 1024 ** 2).toFixed(1) + " MiB";
  }
  function fmtUptime(sec) {
    if (!sec) return "—";
    sec = Math.floor(sec);
    const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return h ? `${h} 时 ${m} 分` : (m ? `${m} 分 ${s} 秒` : `${s} 秒`);
  }
  function fmtNum(n, digits = 1) {
    if (n === null || n === undefined || Number.isNaN(n)) return "—";
    return Number(n).toFixed(digits).replace(/\.0+$/, "");
  }
  const STATE_TEXT = {
    idle: "未运行", starting: "加载中", ready: "启动中", loaded: "运行中",
    stopping: "停止中", error: "出错", external: "运行中",
  };

  // 上下文常用值；KV 按引擎的 int8 存储估算（1,056 字节/token）
  const CONTEXT_PRESETS = [8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576];
  const CONTEXT_LABELS = {
    8192: "8,192（默认）",
    16384: "16,384",
    32768: "32,768",
    65536: "65,536（64K）",
    131072: "131,072（128K）",
    262144: "262,144（256K）",
    524288: "524,288（512K）",
    1048576: "1,048,576（1M，模型上限）",
  };

  function fillContextSelect(sel, current) {
    if (!sel) return;
    const value = Number(current) || 131072;
    const values = new Set(CONTEXT_PRESETS);
    values.add(value);
    sel.innerHTML = "";
    [...values].sort((a, b) => a - b).forEach((v) => {
      const opt = document.createElement("option");
      opt.value = String(v);
      opt.textContent = CONTEXT_LABELS[v] || Number(v).toLocaleString();
      sel.appendChild(opt);
    });
    sel.value = String(value);
  }

  function ctxNote(tokens) {
    const n = Number(tokens) || 0;
    const plan = store.plan;
    if (plan && plan.model && plan.tiers) {
      const gpu = plan.tiers.find((t) => t.key === "gpu");
      const kvPart = gpu && gpu.parts.find((p) => p.label.startsWith("KV"));
      if (kvPart) {
        const perSlot = kvPart.gib;                       // 规划里就是「单槽 @ 规划上下文」
        const scaled = n / (plan.knobs.ctx || 1);
        const gib = perSlot * scaled;
        return `${plan.knobs.kv} KV 约 ${gib >= 1 ? gib.toFixed(2) + " GiB" : (gib * 1024).toFixed(0) + " MB"} / 槽`
          + `（${(plan.knobs.max_running || 8)} 槽弹性增长）`;
      }
    }
    const mb = (n * 1056) / 1024 / 1024;
    return `KV 约占 ${mb >= 1024 ? (mb / 1024).toFixed(2) + " GB" : mb.toFixed(0) + " MB"} / 槽 · 越大越吃显存`;
  }


  /* ---------------- 主题（白天 / 夜间 / 跟随系统） ---------------- */
  const THEME_MQ = window.matchMedia("(prefers-color-scheme: dark)");

  function themeMode() {
    return (store.settings && store.settings.theme) || "auto";
  }

  function applyTheme() {
    const mode = themeMode();
    const dark = mode === "dark" || (mode === "auto" && THEME_MQ.matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    try { localStorage.setItem("basalt.theme", mode); } catch (e) {}
    renderThemePicker();
    const label = $("#st-theme-state");
    if (label) {
      const now = dark ? "夜间" : "白天";
      label.textContent = mode === "auto" ? `跟随系统 · 当前${now}` : now;
    }
  }

  /** 侧栏快捷配置与当前设置保持一致 */
  function syncQuickControls() {
    const s = store.settings || {};
    const qTheme = $("#q-theme");
    if (qTheme) {
      const v = s.theme || "auto";
      if (qTheme.value !== v) qTheme.value = v;
    }
    const qLocale = $("#q-locale");
    if (qLocale) {
      const v = s.locale || "auto";
      if (qLocale.value !== v) qLocale.value = v;
    }
  }

  /** 设置页里的外观按钮高亮 */
  function renderThemePicker() {
    const mode = themeMode();
    $$("[data-theme-opt]").forEach((btn) => {
      btn.classList.toggle("on", btn.dataset.themeOpt === mode);
    });
  }

  async function setTheme(mode) {
    const res = await api("/api/settings", { settings: { theme: mode } });
    if (!res.ok) { toast(res.error || "保存失败", true); return; }
    store.settings = res.settings;
    applyTheme();
  }

  /* ---------------- 导航 ---------------- */
  function go(page) {
    if (!PAGE_TITLES[page]) page = "overview";
    store.page = page;
    $$(".nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.page === page));
    $$(".page").forEach((el) => { el.hidden = el.id !== "page-" + page; });
    $("#page-title").textContent = PAGE_TITLES[page];
    if (page === "engines") loadEngines();
    if (page === "models") loadModels();
    if (page === "monitor") startMonitorLoop(); else stopMonitorLoop();
    if (page === "settings") { fillSettings(); loadDetect(); }
    if (page === "run") fillRun();
    if (page === "chat") renderChatPage();
    if (page === "overview") renderOverview();
  }
  $$(".nav-item").forEach((btn) => btn.addEventListener("click", () => { go(btn.dataset.page); location.hash = btn.dataset.page; }));

  /* ---------------- 状态轮询 ---------------- */
  async function poll() {
    const data = await api("/api/state");
    if (!data || !data.ok) return;
    store.settings = data.settings || store.settings;
    store.engine = data.engine || null;
    store.machine = data.machine || null;
    store.engineVersion = data.engine_version || store.engineVersion || "";
    store.launcherVersion = data.launcher_version || store.launcherVersion || "";
    store.pythonEnv = data.python_env || store.pythonEnv || {};
    store.dataDir = data.data_dir || store.dataDir || "";
    store.modelMeta = data.model_meta || store.modelMeta || {};
    store.autostartInfo = data.autostart || store.autostartInfo || {};
    store.web = data.web || store.web || {};
    const phase = (data.engine || {}).phase;
    if (phase !== store.lastPhase) {
      store.lastPhase = phase;
      store.phaseSince = Date.now();
    }
    applyTheme();
    syncQuickControls();
    if (window.I18N) {
      // 只在「设置里的语言」发生变化时同步，避免每次轮询把用户刚切的语言顶回去
      const setting = (store.settings || {}).locale || "auto";
      if (setting !== store.localeSetting) {
        store.localeSetting = setting;
        const want = window.I18N.resolve(setting);
        if (want !== window.I18N.locale) window.I18N.setLocale(want);
      }
    }
    renderHeader();
    if (store.page === "overview") renderOverview();
    if (store.page === "run") { renderRunAddresses(); updateRunLock(); }
    if (store.page === "chat") updateChatHeader();
    if (store.page === "settings" && !store.settingsFilled) fillSettings();
  }

  function renderAbout() {
    const set = (id, text) => { const el = $(id); if (el) el.textContent = text || "—"; };
    set("#about-app", store.launcherVersion ? "v" + store.launcherVersion : "—");
    set("#about-engine", store.engineVersion ? "Basalt " + store.engineVersion : "—");
    const py = store.pythonEnv || {};
    set("#about-python", py.version ? `${py.version}（${py.source || "自动"}）` : "—");
    set("#about-data", store.dataDir || "—");
  }

  function renderHeader() {
    const e = store.engine || {};
    const names = { idle: "未运行", starting: "加载中", ready: "启动中", loaded: "运行中", stopping: "停止中", error: "出错", external: "运行中" };
    const phase = e.phase || "idle";
    $("#top-state").innerHTML = `<span class="dot dot-${phase}"></span>${names[phase] || phase}`;
    const ver = store.engineVersion ? ` ${store.engineVersion}` : "";
    $("#top-engine").textContent = "Basalt" + ver;
    const brandVer = $("#brand-app-ver");
    if (brandVer) brandVer.textContent = store.launcherVersion || "—";
    renderAbout();
    $("#top-model").textContent = e.model || (store.modelMeta && store.modelMeta.name)
      || (store.settings.last_model ? store.settings.last_model.split("\\").pop().replace(/\.basalt$/i, "") : "未选择模型");
    const dot = $("#side-dot");
    dot.className = "dot dot-" + (phase === "external" ? "loaded" : phase);
    $("#side-status-main").textContent = names[phase] || phase;
    let sub = `Basalt${ver} · 等待启动`;
    if (phase === "loaded") sub = `Basalt${ver} · 端口 ${e.port}`;
    else if (phase === "starting" || phase === "ready") sub = `Basalt${ver} · 正在加载权重…`;
    else if (phase === "error") sub = (e.error || "启动失败").slice(0, 40);
    else if (phase === "external") sub = `Basalt${ver} · 端口 ${e.port}`;
    $("#side-status-sub").textContent = sub;
  }

  /* ---------------- 概览 ---------------- */
  function renderOverview() {
    const e = store.engine || {};
    const live = e.live || {};
    const last = live.last || {};
    const m = store.machine || {};
    const hwGpus = ((store.hw || {}).gpus || []).slice()
      .sort((a, b) => Number(a.index ?? 0) - Number(b.index ?? 0));
    const machineGpus = (m.gpus || []).slice()
      .sort((a, b) => Number(a.index ?? 0) - Number(b.index ?? 0));
    const gpus = hwGpus.length ? hwGpus : machineGpus;
    const phase = e.phase || "idle";
    const settings = store.settings || {};
    const port = e.port || settings.port || 8080;
    const ctx = live.context || {};

    // —— 引擎（Basalt）：版本、进程、端口、运行时长
    $("#ov-engine-name").textContent = "Basalt";
    $("#ov-engine-ver").textContent = store.engineVersion ? `v${store.engineVersion}` : "版本未知";
    const pid = e.pid ? `pid ${e.pid}` : "pid —";
    // 自己启动的引擎用启动器记录的时长；外部引擎才问 /v1/status
    const up = fmtUptime(e.uptime || live.uptime_s);
    let engineMeta;
    if (phase === "loaded") engineMeta = `运行中 · ${pid} · 端口 ${port} · 已运行 ${up}`;
    else if (phase === "starting" || phase === "ready") {
      const secs = store.phaseSince ? Math.round((Date.now() - store.phaseSince) / 1000) : 0;
      const prog = loadProgress();
      engineMeta = `加载权重中${prog ? ` · ${prog}` : ""} · ${pid} · 端口 ${port} · 已等待 ${secs} 秒`;
      if (secs > 180) engineMeta += "（偏久：看下面日志，内存/显存不足时会慢）";
    }
    else if (phase === "stopping") engineMeta = "正在停止…";
    else if (phase === "external") engineMeta = `运行中 · 端口 ${port}`
      + ((e.uptime || live.uptime_s) ? ` · 已运行 ${up}` : "");
    else if (phase === "error") engineMeta = `出错：${e.error || "启动失败"}`;
    else engineMeta = `未启动 · 默认端口 ${port} · ${settings.lan ? "已配置局域网访问" : "仅本机"}`;
    $("#ov-engine-meta").textContent = engineMeta;

    // —— 模型（Qwen）：体积、格式、上下文、量化、文件
    const meta = store.modelMeta || {};
    const modelName = e.model || meta.name || "";
    $("#ov-model").textContent = modelName || "未选择模型";
    const bits = [];
    if (modelName) {
      if (meta.exists) {
        if (meta.size) bits.push(fmtBytes(meta.size));
        if (meta.version) bits.push(`格式 v${meta.version}`);
        const ctxN = ctx.max_positions || settings.max_context;
        if (ctxN) bits.push(`上下文 ${Number(ctxN).toLocaleString()}`);
        if (settings.kv) bits.push(`KV ${settings.kv}`);
        if (settings.vision && settings.vision !== "off") bits.push(`视觉 ${settings.vision}`);
        bits.push(phase === "loaded" && e.model === modelName ? "已加载" : "未加载");
      } else {
        bits.push("文件不存在");
      }
    } else {
      bits.push("到「模型管理」导入 .basalt");
    }
    $("#ov-model-meta").textContent = bits.join(" · ");
    $("#ov-model-path").textContent = meta.path || "";

    const running = phase === "loaded" || phase === "ready" || phase === "starting" || phase === "external";
    $("#ov-start").disabled = running;
    $("#ov-stop").disabled = phase !== "loaded" && phase !== "ready";
    $("#ov-restart").disabled = !running;

    $("#ov-dec").textContent = last.decode_tps ? fmtNum(last.decode_tps, 0) : "—";
    $("#ov-dec-hint").textContent = last.decode_tps ? "最近一次请求" : "等待请求";
    $("#ov-pre").textContent = last.prompt_tps ? fmtNum(last.prompt_tps, 0) : "—";
    $("#ov-pre-foot").textContent = last.ttft_ms ? `预填充 ${fmtNum(last.ttft_ms, 0)} ms` : "—";
    const acc = last.drafts ? (last.drafts_ok / last.drafts) * 100 : null;
    $("#ov-acc").textContent = acc === null ? "—" : fmtNum(acc, 0);
    $("#ov-acc-unit").style.visibility = acc === null ? "hidden" : "visible";
    $("#ov-acc-foot").textContent = last.drafts ? `草稿 ${last.drafts_ok}/${last.drafts}` : "—";

    const vTotal = gpus.reduce((sum, g) => sum + (Number(g.vram_total_mib) || 0), 0);
    const vUsed = gpus.reduce((sum, g) => sum + (Number(g.vram_used_mib) || 0), 0);
    $("#ov-vram-text").textContent = vTotal
      ? `${Math.round(vUsed).toLocaleString()} / ${Math.round(vTotal).toLocaleString()} MiB`
        + (gpus.length > 1 ? t("· {n} 卡合计", { n: gpus.length }) : "")
      : "—";
    $("#ov-vram-bar").style.width = vTotal ? Math.min(100, (vUsed / vTotal) * 100) + "%" : "0%";
    const ramTotal = (live.ram && live.ram.total_gib) || (m.ram_total ? m.ram_total / 1024 ** 3 : 0);
    const ramUsed = (live.ram && live.ram.used_gib) || (m.ram_total ? (m.ram_total - m.ram_available) / 1024 ** 3 : 0);
    $("#ov-ram-text").textContent = ramTotal ? `${fmtNum(ramUsed, 1)} / ${fmtNum(ramTotal, 1)} GiB` : "—";
    $("#ov-ram-bar").style.width = ramTotal ? Math.min(100, (ramUsed / ramTotal) * 100) + "%" : "0%";
    const gpuBox = $("#ov-gpus");
    if (gpuBox) {
      if (!gpus.length) {
        gpuBox.innerHTML = '<div class="gpu-line">没有检测到 NVIDIA 显卡</div>';
      } else {
        gpuBox.innerHTML = gpus.map((g, i) => {
          const total = Number(g.vram_total_mib) || 0;
          const used = Number(g.vram_used_mib) || 0;
          const pct = total ? Math.min(100, (used / total) * 100) : 0;
          const multi = gpus.length > 1;
          const role = multi ? (i === 0 ? "主卡" : (i === 1 ? "副卡" : t("卡 {n}", { n: i + 1 }))) : "";
          const cls = multi ? (i === 0 ? "ov-gpu-item main" : "ov-gpu-item second") : "ov-gpu-item";
          const power = (g.power_w !== undefined && g.power_w !== null)
            ? ` · ${fmtNum(g.power_w, 0)} W`
            : (i === 0 && live.gpu && live.gpu.power_w ? ` · ${fmtNum(live.gpu.power_w, 0)} W` : "");
          return `<div class="${cls}">`
            + `<div class="ov-gpu-top"><span class="ov-gpu-title">`
            + (role ? `<span class="ov-gpu-role">${escapeHtml(role)}</span>` : "")
            + `GPU ${escapeHtml(String(g.index ?? i))} · ${escapeHtml(g.name || "NVIDIA GPU")}</span>`
            + `<span class="ov-gpu-mem">${Math.round(used).toLocaleString()} / ${Math.round(total).toLocaleString()} MiB</span></div>`
            + `<div class="bar ov-gpu-bar"><i style="width:${pct}%"></i></div>`
            + `<div class="ov-gpu-stats">${fmtNum(g.temp_c, 0)}°C · 占用 ${fmtNum(g.util, 0)}%${power}</div></div>`;
        }).join("");
      }
    }

    drawSpark(e.samples || []);
    renderLogPreview();
  }

  /* ---------------- 热门 .basalt 模型（魔搭） ---------------- */
  async function loadHot(force) {
    const data = await api("/api/hot-models" + (force ? "?refresh=1" : ""));
    store.hot = data;
    renderHot();
  }

  function renderHot() {
    const list = $("#hot-list");
    const state = $("#hot-state");
    const source = $("#hot-source");
    const note = $("#hot-note");
    if (!list) return;
    const data = store.hot || {};
    const requested = data.requested || data.source || "huggingface";
    source.textContent = requested === "modelscope" ? "魔搭" : "HuggingFace";

    const notes = [];
    if (data.note) notes.push(data.note);
    if (requested === "modelscope" && data.token_set === false) notes.push("还没填魔搭访问令牌，在「设置 → 模型榜单来源」里填一次");
    if (notes.length) {
      note.hidden = false;
      note.textContent = notes.join("；");
    } else {
      note.hidden = true;
    }

    if (!data.ok || data.reason === "error") {
      state.textContent = "拉取失败";
      list.innerHTML = `<div class="empty-sub">${escapeHtml(data.error || "接口暂时不可用，稍后再试")}</div>`;
      return;
    }

    const items = data.items || [];
    if (!items.length) {
      state.textContent = "没有结果";
      list.innerHTML = `<div class="empty-sub">这个来源上没搜到 .basalt 模型。</div>`;
      return;
    }

    state.textContent = data.cached ? "缓存" : "按下载量";
    list.innerHTML = items.map((it, i) => `
      <a class="hot-row" href="${escapeHtml(it.url)}" target="_blank" rel="noreferrer" title="${escapeHtml(it.id)}">
        <span class="hot-rank">${i + 1}</span>
        <span class="hot-main">
          <span class="hot-name">${escapeHtml(it.name)}</span>
          <span class="hot-sub">${escapeHtml(it.namespace)}${it.size ? " · " + fmtBytes(it.size) : ""}${it.hot ? " · 热门" : ""}</span>
        </span>
        <span class="hot-stat">↓ ${Number(it.downloads || 0).toLocaleString()} · ★ ${it.stars || 0}</span>
      </a>`).join("");
  }

  function drawSpark(samples) {
    const cv = $("#ov-spark");
    if (!cv || !cv.getContext) return;
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth || 300, h = 56;
    cv.width = w * dpr; cv.height = h * dpr;
    const ctx = cv.getContext("2d");
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, w, h);
    const vals = samples.map((s) => s.v).filter((v) => v > 0).slice(-60);
    ctx.strokeStyle = cssVar("--line", "#e7dfd3");
    ctx.lineWidth = 1;
    for (let i = 1; i <= 2; i++) {
      const y = (h / 3) * i;
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    }
    if (!vals.length) {
      ctx.fillStyle = cssVar("--muted-2", "#b3a89c");
      ctx.font = "11px system-ui";
      ctx.fillText(window.I18N ? window.I18N.t("还没有解码采样") : "还没有解码采样", 4, h / 2 + 4);
      return;
    }
    const max = Math.max(...vals, 1) * 1.15;
    const step = w / Math.max(vals.length - 1, 1);
    ctx.beginPath();
    vals.forEach((v, i) => {
      const x = i * step;
      const y = h - (v / max) * (h - 6) - 3;
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    });
    ctx.strokeStyle = cssVar("--accent", "#4176e6");
    ctx.lineWidth = 1.8;
    ctx.lineJoin = "round";
    ctx.stroke();
    ctx.lineTo(w, h); ctx.lineTo(0, h); ctx.closePath();
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, cssVar("--accent-soft", "rgba(65,118,230,.18)"));
    grad.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = grad;
    ctx.fill();
  }

  /* ---------------- 日志 ---------------- */
  async function pollLogs() {
    const data = await api(`/api/logs?after=${store.logCursor}`);
    if (!data || !data.ok) return;
    if (data.lines && data.lines.length) {
      store.logLines.push(...data.lines);
      if (store.logLines.length > 1200) store.logLines = store.logLines.slice(-900);
      store.logCursor = data.next;
      renderConsole();
      if (store.page === "overview") renderLogPreview();
    }
  }

  function renderConsole() {
    const el = $("#run-log");
    if (!el) return;
    if (!store.logLines.length) { el.textContent = "（启动后这里显示引擎输出）"; return; }
    const nearBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 60;
    el.innerHTML = store.logLines.slice(-600).map((line) => {
      const cls = line.kind && line.kind !== "out" ? ` class="l-${line.kind}"` : "";
      return `<span${cls}>${escapeHtml(line.text)}</span>`;
    }).join("\n");
    if (nearBottom) el.scrollTop = el.scrollHeight;
    const phase = (store.engine || {}).phase || "idle";
    $("#run-log-state").textContent = STATE_TEXT[phase] || phase;
  }

  function renderLogPreview() {
    const el = $("#ov-log");
    if (!el) return;
    const lines = store.logLines.slice(-10);
    el.textContent = lines.length ? lines.map((l) => l.text).join("\n") : "（暂无日志）";
  }

  function escapeHtml(text) {
    return String(text).replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  }

  function configLanUrl(port) {
    const ip = (store.ips && store.ips[0]) || "<本机IP>";
    return `http://${ip}:${port}/v1`;
  }

  /** 从最近的日志里找引擎的“loading model weights [====>   ] 13.4/19.6 GiB”进度。 */
  function loadProgress() {
    const lines = store.logLines.slice(-80);
    for (let i = lines.length - 1; i >= 0; i--) {
      const m = /loading model weights.*?\]\s*([\d.]+)\/([\d.]+)\s*GiB/.exec(lines[i].text || "");
      if (m) return `${m[1]} / ${m[2]} GiB`;
    }
    return "";
  }

  /* ---------------- 模型管理 ---------------- */
  async function loadModels() {
    const data = await api("/api/models");
    if (!data.ok) return;
    store.models = data.models || [];
    const body = $("#md-body");
    const empty = $("#md-empty");
    body.innerHTML = "";
    empty.hidden = store.models.length > 0;

    store.models.forEach((row) => {
      const tr = document.createElement("tr");
      const tags = row.valid
        ? `<span class="tag ok">v${row.version}</span>`
        : `<span class="tag bad">无效</span>`;
      tr.innerHTML = `
        <td><div class="name">${escapeHtml(row.name)}</div>${row.valid ? "" : `<div class="path" style="color:var(--fail)">${escapeHtml(row.error || "")}</div>`}</td>
        <td>${fmtBytes(row.size)}</td>
        <td>${tags}</td>
        <td><div class="path" title="${escapeHtml(row.path)}">${escapeHtml(row.path)}</div></td>
        <td class="right"><div class="row-actions">
          <button class="mini" data-act="use" data-id="${row.id}">在运行页使用</button>
          <button class="mini" data-act="reveal" data-path="${escapeHtml(row.path)}">打开位置</button>
          <button class="mini" data-act="remove" data-id="${row.id}">移除</button>
        </div></td>`;
      body.appendChild(tr);
    });

    body.querySelectorAll("button[data-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const act = btn.dataset.act;
        if (act === "use") {
          await useModel(btn.dataset.id);
        } else if (act === "reveal") {
          await api("/api/models/reveal", { path: btn.dataset.path });
        } else if (act === "remove") {
          if (!confirm("从列表移除这个模型？文件不会被删除。")) return;
          const res = await api("/api/models/remove", { id: btn.dataset.id, delete_file: false });
          toast(res.message || res.error, !res.ok);
          await loadModels();
        }
      });
    });
    fillRunModelOptions();
    if (store.page === "settings") fillAutoModelSelect(store.settings.auto_model || "");
  }

  async function persistCurrentModel(path) {
    if (!path) return;
    const res = await api("/api/settings", { settings: { last_model: path } });
    if (!res.ok) { toast(res.error || "切换模型失败", true); return; }
    store.settings = res.settings;
    renderHeader();
  }

  async function useModel(id) {
    const m = store.models.find((x) => x.id === id);
    if (!m) return;
    go("run");
    if (engineBusy()) {      // 运行中参数锁定，改了也不会保存
      toast("模型运行中，停止后才能在运行页切换模型");
      return;
    }
    const sel = $("#run-model");
    if (sel) sel.value = m.path;
    await persistCurrentModel(m.path);
    schedulePlan();
    toast(`已在运行页选择：${m.name}`);
  }

  async function importModel() {
    const picked = await api("/api/models/pick", { mode: "file" });
    if (!picked.ok) return;
    if (!picked.path) return;
    const res = await api("/api/models/import", { path: picked.path });
    toast(res.message || res.error, !res.ok);
    if (res.ok) { await loadModels(); await poll(); }
  }

  /* ---------------- 运行 ---------------- */
  /* ---------------- 运行页：引擎在跑时锁参数 ---------------- */
  const RUN_FIELDS = [
    "#run-model", "#run-port", "#run-ctx", "#run-kv", "#run-running", "#run-vision",
    "#run-ple", "#run-spec", "#run-cache", "#run-vram", "#run-ram", "#run-extra", "#run-lan",
    "#run-kvres", "#run-gpu-mode", "#run-peer-reserve", "#run-resident",
  ];
  const BUSY_PHASES = ["starting", "ready", "loaded", "stopping", "external"];

  function engineBusy() {
    return BUSY_PHASES.includes((store.engine || {}).phase || "idle");
  }

  function gpuListFromSpec(spec) {
    return String(spec || "").split(",").map((s) => s.trim())
      .filter((s, i, arr) => /^\d+$/.test(s) && arr.indexOf(s) === i)
      .sort((a, b) => Number(a) - Number(b));
  }

  function selectedGpuIds() {
    const inputs = $$("#run-gpus input[type=checkbox]");
    if (!inputs.length) return gpuListFromSpec((store.settings || {}).gpu || "0");
    return inputs.filter((x) => x.checked).map((x) => x.value)
      .sort((a, b) => Number(a) - Number(b));
  }

  /** 按检测到的显卡重建勾选项；force=true 时按已保存的 gpu 设置重新勾选 */
  function renderGpuPicker(force) {
    const box = $("#run-gpus");
    if (!box) return;
    const gpus = ((store.hw || {}).gpus || []).slice()
      .sort((a, b) => Number(a.index ?? 0) - Number(b.index ?? 0));
    const sig = gpus.map((g) => `${g.index}|${g.name}|${g.vram_total_mib}`).join(";");
    if (!force && sig === store.gpuPickerSig && box.querySelector("input")) {
      syncGpuMode();
      return;
    }
    store.gpuPickerSig = sig;
    if (!gpus.length) {
      box.innerHTML = '<span class="field-note">未检测到 NVIDIA 显卡（等待硬件检测…）</span>';
      return;
    }
    const chosen = new Set(gpuListFromSpec((store.settings || {}).gpu || "0"));
    box.innerHTML = "";
    gpus.forEach((g) => {
      const idx = String(g.index ?? 0);
      const label = document.createElement("label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.value = idx;
      input.checked = chosen.has(idx);
      const name = document.createElement("span");
      const vram = Math.round((Number(g.vram_total_mib) || 0) / 1024);
      name.textContent = `GPU ${idx} · ${g.name || "未知显卡"} · ${vram} GB`;
      label.append(input, name);
      box.append(label);
    });
    syncGpuMode();
  }

  function setGpuPicker(spec) {
    const chosen = new Set(gpuListFromSpec(spec || "0"));
    $$("#run-gpus input[type=checkbox]").forEach((el) => { el.checked = chosen.has(el.value); });
    syncGpuMode();
  }

  /** 多卡模式只在勾选 2 张及以上时可用；单卡时清空 gpu_mode，避免引擎报错 */
  function syncGpuMode() {
    const locked = engineBusy();
    const multi = selectedGpuIds().length > 1;
    const sel = $("#run-gpu-mode");
    if (sel) {
      if (!multi) sel.value = "";
      else if (!sel.value) sel.value = "peer";
      sel.disabled = locked || !multi;
    }
    const peer = $("#run-peer-reserve");
    if (peer) peer.disabled = locked || !multi || !sel || sel.value !== "peer";
    const resident = $("#run-resident");
    if (resident) resident.disabled = locked;
    $$("#run-gpus input[type=checkbox]").forEach((el) => { el.disabled = locked; });
  }

  function updateRunLock() {
    const locked = engineBusy();
    RUN_FIELDS.forEach((sel) => {
      const el = $(sel);
      if (el) el.disabled = locked;
    });
    const start = $("#run-start");
    if (start) start.disabled = locked;
    const badge = $("#run-saved");
    if (badge) {
      badge.textContent = locked
        ? "模型运行中 · 参数已锁定，停止后可改"
        : "改动会自动保存";
    }
    const hint = $("#run-lock-note");
    if (hint) hint.hidden = !locked;
    syncGpuMode();
  }

  function fillRunModelOptions() {
    const sel = $("#run-model");
    if (!sel) return;
    const current = store.settings.last_model || "";
    sel.innerHTML = "";
    const valid = store.models.filter((m) => m.valid || !m.exists ? true : false);
    if (!store.models.length) {
      sel.innerHTML = `<option value="">（还没有模型，请先导入）</option>`;
      return;
    }
    store.models.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m.path;
      opt.textContent = `${m.name}${m.valid ? "" : "（无效）"}`;
      if (m.path === current) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function fillRun() {
    fillRunModelOptions();
    const s = store.settings;
    $("#run-port").value = s.port ?? 8080;
    fillContextSelect($("#run-ctx"), s.max_context ?? 131072);
    $("#run-ctx-note").textContent = ctxNote($("#run-ctx").value);
    $("#run-kv").value = s.kv || "int8";
    $("#run-kvres").value = s.kv_resident || 0;
    $("#run-running").value = s.max_running ?? 1;
    $("#run-vision").value = s.vision || "dynamic";
    $("#run-ple").value = s.ple_io || "direct";
    $("#run-spec").value = s.spec ?? 8;
    $("#run-vram").value = s.vram_reserve_mib ?? 700;
    $("#run-ram").value = s.ram_reserve_mib ?? 2048;
    $("#run-cache").value = s.expert_cache || "auto";
    $("#run-extra").value = s.extra_args || "";
    $("#run-gpu-mode").value = s.gpu_mode || "";
    $("#run-peer-reserve").value = s.peer_reserve_mib ?? 0;
    $("#run-resident").value = s.resident_budget_gib ?? 0;
    renderGpuPicker(true);
    $("#run-lan").checked = !!s.lan;
    renderRunAddresses();
    renderConsole();
    updateRunLock();
    loadRunPlan();
  }

  function collectRunSettings() {
    const gpuIds = selectedGpuIds();
    const multiGpu = gpuIds.length > 1;
    return {
      port: Number($("#run-port").value) || 8080,
      max_context: Number($("#run-ctx").value) || 131072,
      kv: $("#run-kv").value,
      max_running: Number($("#run-running").value) || 1,
      kv_resident: Number($("#run-kvres").value) || 0,
      vision: $("#run-vision").value,
      ple_io: $("#run-ple").value,
      vram_reserve_mib: Number($("#run-vram").value) || 700,
      ram_reserve_mib: Number($("#run-ram").value) || 2048,
      expert_cache: ($("#run-cache").value || "").trim() || "auto",
      spec: Number($("#run-spec").value) || 0,
      extra_args: $("#run-extra").value || "",
      lan: $("#run-lan").checked,
      gpu: gpuIds.join(",") || "0",
      gpu_mode: multiGpu ? ($("#run-gpu-mode").value || "peer") : "",
      peer_reserve_mib: Number($("#run-peer-reserve").value) || 0,
      resident_budget_gib: Number($("#run-resident").value) || 0,
    };
  }

  function renderRunAddresses() {
    const e = store.engine || {};
    const s = store.settings;
    const port = e.port || s.port || 8080;
    const host = e.host || "127.0.0.1";
    $("#run-openai").textContent = `http://127.0.0.1:${port}/v1`;
    $("#run-api-port").textContent = String(port);
    $("#run-anthropic").textContent = `http://127.0.0.1:${port}/v1/messages`;
    $("#run-model-name").textContent = e.model || (s.last_model || "").split("\\").pop().replace(/\.basalt$/i, "") || "—";
    const lanOn = e.lan || s.lan;
    const urls = (e.lan_urls || []).length ? e.lan_urls : [configLanUrl(port)];
    $("#run-lan-url").textContent = lanOn ? urls.join("  ") : "（未开启）";
    // 显示「已保存」的 Key；引擎在跑时它可能还是启动时的旧值，不覆盖用户输入
    const key = s.api_key || e.api_key || "";
    const keyInput = $("#run-key");
    if (keyInput && document.activeElement !== keyInput && keyInput.value !== key) {
      keyInput.value = key;
    }
    const keyNote = $("#run-key-note");
    if (keyNote) {
      const stale = Boolean(e.api_key && s.api_key && e.api_key !== s.api_key);
      keyNote.hidden = !stale;
      keyNote.textContent = stale ? "引擎正在使用启动时的 Key，保存后重启引擎生效" : "";
    }
    $("#run-log-state").textContent = STATE_TEXT[e.phase || "idle"] || "";
  }

  async function startEngine() {
    let path = $("#run-model").value;
    if (!path) path = store.settings.last_model || "";
    if (!path) { toast("先到「模型管理」导入一个 .basalt", true); return; }
    // 只有停在「运行」页时才把表单值当作本轮参数，避免概览页的启动把表单默认值写回去
    let settings = store.settings;
    if (store.page === "run") settings = collectRunSettings();
    const saved = await api("/api/settings", { settings });
    if (saved.ok) store.settings = saved.settings;
    const phase = (store.engine || {}).phase;
    const running = phase === "loaded" || phase === "ready" || phase === "starting" || phase === "external";
    const res = running ? await api("/api/engine/restart", { path }) : await api("/api/engine/start", { path });
    toast(res.message || res.error, !res.ok);
    if (res.ok) { store.logLines = []; store.logCursor = 0; await poll(); }
  }

  async function stopEngine() {
    const res = await api("/api/engine/stop", {});
    toast(res.message || res.error, !res.ok);
    await poll();
  }

  async function restartEngine() {
    const path = $("#run-model").value || store.settings.last_model;
    const res = await api("/api/engine/restart", { path });
    toast(res.message || res.error, !res.ok);
    store.logLines = []; store.logCursor = 0;
    await poll();
  }

  /* ---------------- 对话（性能自测） ---------------- */
  /** 极简 Markdown：先转义再处理粗体/行内代码/标题行，够看就行。 */
  function mdLite(text) {
    return escapeHtml(text)
      .replace(/^#{1,6}\s+(.+)$/gm, '<div class="md-h">$1</div>')
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  /** 对话内容放 sessionStorage：刷新窗口不丢上下文，关掉窗口自然清掉。 */
  function persistChat() {
    try {
      sessionStorage.setItem("basalt.chat", JSON.stringify({
        messages: store.chat.messages, decode: store.chat.decode, last: store.chat.last,
      }));
    } catch { /* 忽略 */ }
  }

  function restoreChat() {
    try {
      const raw = sessionStorage.getItem("basalt.chat");
      if (!raw) return;
      const saved = JSON.parse(raw);
      if (saved && Array.isArray(saved.messages)) {
        store.chat = {
          messages: saved.messages,
          decode: Array.isArray(saved.decode) ? saved.decode : [],
          last: saved.last || null,
          busy: false,
        };
      }
    } catch { /* 忽略 */ }
  }

  /** 采样参数的偏好记在 localStorage，刷新不用每次重设。 */
  function saveChatOpts() {
    try {
      localStorage.setItem("basalt.chatOpts", JSON.stringify({
        temp: $("#chat-temp").value,
        maxtok: $("#chat-maxtok").value,
        effort: $("#chat-effort").value,
      }));
    } catch { /* 忽略 */ }
  }

  function restoreChatOpts() {
    try {
      const raw = localStorage.getItem("basalt.chatOpts");
      if (!raw) return;
      const opts = JSON.parse(raw);
      if (opts.temp !== undefined) $("#chat-temp").value = opts.temp;
      if (opts.maxtok !== undefined) $("#chat-maxtok").value = opts.maxtok;
      if (opts.effort !== undefined) $("#chat-effort").value = opts.effort;
    } catch { /* 忽略 */ }
  }

  function updateChatHeader() {    const e = store.engine || {};
    const loaded = e.phase === "loaded";
    $("#chat-model").textContent = loaded ? `${e.model} · 端口 ${e.port}` : "引擎未运行";
    $("#chat-hint").textContent = loaded ? "每条回复下面给出引擎自己测的速度" : "引擎没在运行，先到「运行」启动模型";
    if (!store.chat.busy) $("#chat-send").disabled = !loaded;
  }

  function renderChatPage() {
    updateChatHeader();
    renderChat();
    renderChatStats();
    if ((store.engine || {}).phase === "loaded") $("#chat-text").focus();
  }

  function renderChat() {
    const log = $("#chat-log");
    if (!log) return;
    const messages = store.chat.messages;
    log.innerHTML = "";
    if (!messages.length) {
      log.innerHTML = `<div class="chat-empty">发一条消息试试。每条回复下面会写明首字延迟、解码速度、预填充速度和草稿命中率，下方的统计条是本次会话的汇总。</div>`;
      return;
    }
    messages.forEach((m) => {
      const div = document.createElement("div");
      div.className = "msg " + (m.role === "user" ? "user" : (m.error ? "err" : "bot"));
      if (m.role === "assistant" && !m.error) div.innerHTML = mdLite(m.content.trim());
      else div.textContent = m.content.trim();
      if (m.meta) {
        const meta = document.createElement("div");
        meta.className = "msg-meta";
        meta.textContent = m.meta;
        div.appendChild(meta);
      }
      log.appendChild(div);
    });
    log.scrollTop = log.scrollHeight;
  }

  function renderChatStats() {
    const strip = $("#chat-stats");
    if (!strip) return;
    const last = store.chat.last;
    if (!last) {
      strip.hidden = true;
      $("#chat-ctx").hidden = true;
      return;
    }
    strip.hidden = false;
    const t = last.timings || {};
    const u = last.usage || {};
    $("#cs-ttft").textContent = t.ttft_ms ? `${Math.round(t.ttft_ms)} ms` : "—";
    $("#cs-decode").textContent = t.decode_tps ? `${t.decode_tps.toFixed(0)} tok/s` : "—";
    $("#cs-prefill").textContent = t.prompt_tps ? `${Math.round(t.prompt_tps)} tok/s` : "—";
    $("#cs-draft").textContent = t.drafts ? `${Math.round((100 * t.drafts_ok) / t.drafts)}%（${t.drafts_ok}/${t.drafts}）` : "—";
    $("#cs-tokens").textContent = u.completion_tokens ? String(u.completion_tokens) : "—";
    const vals = store.chat.decode.filter((v) => v > 0);
    $("#cs-avg").textContent = vals.length
      ? `${(vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(0)} / ${Math.max(...vals).toFixed(0)} tok/s`
      : "—";

    // 上下文用量：让“长对话”看得见
    const live = (store.engine || {}).live || {};
    const maxCtx = (live.context || {}).max_positions || store.settings.max_context || 131072;
    const used = (u.prompt_tokens || 0) + (u.completion_tokens || 0);
    const pct = maxCtx ? (used / maxCtx) * 100 : 0;
    const ctxEl = $("#chat-ctx");
    if (used) {
      ctxEl.hidden = false;
      ctxEl.innerHTML = `上下文 ${used.toLocaleString()} / ${Number(maxCtx).toLocaleString()}（${pct.toFixed(1)}%）`
        + (last.truncated ? ` · <span class="warn">⚠ 输出被 max_tokens 截断</span>` : "");
    } else {
      ctxEl.hidden = true;
    }
  }

  async function sendChat() {
    if (store.chat.busy) return;
    const text = $("#chat-text").value.trim();
    if (!text) return;
    const e = store.engine || {};
    if (e.phase !== "loaded") { toast("引擎没在运行，先到「运行」启动模型", true); return; }

    store.chat.messages.push({ role: "user", content: text });
    $("#chat-text").value = "";
    store.chat.busy = true;
    $("#chat-send").disabled = true;
    persistChat();
    renderChat();

    const log = $("#chat-log");
    const pending = document.createElement("div");
    pending.className = "msg bot pending";
    pending.textContent = "生成中…";
    log.appendChild(pending);
    log.scrollTop = log.scrollHeight;

    const body = {
      messages: store.chat.messages.filter((m) => !m.error).map((m) => ({ role: m.role, content: m.content })),
      max_tokens: Number($("#chat-maxtok").value) || 2048,
      temperature: Number($("#chat-temp").value),
      effort: $("#chat-effort").value,
    };
    try {
      const res = await api("/api/chat", body);
      pending.remove();
      if (!res.ok) {
        store.chat.messages.push({ role: "assistant", content: res.error || "请求失败", error: true });
        toast(res.error || "请求失败", true);
        return;
      }
      const t = res.timings || {};
      const u = res.usage || {};
      const meta = [
        t.ttft_ms ? `首字 ${Math.round(t.ttft_ms)} ms` : "",
        t.decode_tps ? `解码 ${t.decode_tps.toFixed(0)} tok/s` : "",
        t.prompt_tps ? `预填充 ${Math.round(t.prompt_tps)} tok/s` : "",
        u.prompt_tokens ? `输入 ${u.prompt_tokens}` : "",
        u.completion_tokens ? `输出 ${u.completion_tokens}` : "",
        res.seconds ? `总 ${res.seconds}s` : "",
        t.drafts ? `草稿 ${t.drafts_ok}/${t.drafts}` : "",
        res.truncated ? "⚠ 输出被 max_tokens 截断" : "",
      ].filter(Boolean).join(" · ");
      store.chat.messages.push({
        role: "assistant",
        content: res.text || "（这次只有思考内容，没有正文）",
        meta,
      });
      store.chat.last = res;
      if (res.truncated) {
        toast(`输出被 ${body.max_tokens} tokens 截断：把「最大输出」调大，或补一句「继续」`, true);
      }
      if (t.decode_tps) store.chat.decode.push(t.decode_tps);
      if (store.chat.decode.length > 50) store.chat.decode.shift();
    } catch (err) {
      pending.remove();
      store.chat.messages.push({ role: "assistant", content: "请求失败：" + err, error: true });
      toast("请求失败", true);
    } finally {
      store.chat.busy = false;
      $("#chat-send").disabled = (store.engine || {}).phase !== "loaded";
      persistChat();
      renderChat();
      renderChatStats();
    }
  }

  /* ---------------- 检测 ---------------- */
  /* ---------------- 占用预估（运行页顶部） ---------------- */
  const SEG_CLASSES = {
    gpu: ["seg-fixed", "seg-experts", "seg-kv", "seg-other"],
    ram: ["seg-ramexp", "seg-reserve", "seg-other"],
    disk: ["seg-experts", "seg-kv"],
  };
  let planTimer = null;

  function runPlanKnobs() {
    const gpuIds = selectedGpuIds();
    const multiGpu = gpuIds.length > 1;
    return {
      ctx: Number($("#run-ctx").value) || 131072,
      kv: $("#run-kv").value || "int8",
      max_running: Number($("#run-running").value) || 1,
      kv_resident: Number($("#run-kvres").value) || 0,
      vram_reserve_mib: Number($("#run-vram").value) || 700,
      ram_reserve_mib: Number($("#run-ram").value) || 2048,
      expert_cache: ($("#run-cache").value || "").trim() || "auto",
      gpu: gpuIds.join(",") || "0",
      gpu_mode: multiGpu ? ($("#run-gpu-mode").value || "peer") : "",
      peer_reserve_mib: Number($("#run-peer-reserve").value) || 0,
      resident_budget_gib: Number($("#run-resident").value) || 0,
    };
  }

  function schedulePlan() {
    if (planTimer) clearTimeout(planTimer);
    planTimer = setTimeout(() => { saveRunNow(); }, 700);
  }

  async function saveRunNow() {
    const s = store.settings || {};
    if (store.page !== "run" || !s.engine_dir) return;   // 还没拿到状态就先别写
    if (engineBusy()) return;                             // 运行中参数锁死，不写
    const badge = $("#run-saved");
    const settings = collectRunSettings();
    const res = await api("/api/settings", { settings });
    if (!res.ok) {
      if (badge) badge.textContent = "自动保存失败";
      toast(res.error || "自动保存失败", true);
      return;
    }
    store.settings = res.settings;
    if (badge) badge.textContent = "已自动保存 " + new Date().toLocaleTimeString("zh-CN", { hour12: false });
    await loadRunPlan();
  }

  async function loadRunPlan() {
    const model = $("#run-model").value || (store.settings || {}).last_model || "";
    if (!model) { $("#plan-summary").textContent = "先选一个模型"; return; }
    const query = new URLSearchParams({ model });
    Object.entries(runPlanKnobs()).forEach(([k, v]) => query.set(k, String(v)));
    const data = await api("/api/plan?" + query.toString());
    if (!data.ok) { toast(data.error || "规划失败", true); return; }
    if (!data.plan.ok) {
      store.plan = null;
      $("#plan-summary").textContent = data.plan.error || "读不到模型文件";
      return;
    }
    store.plan = data.plan;
    $("#plan-updated").textContent = new Date().toLocaleTimeString("zh-CN", { hour12: false });
    renderPlan();
    const note = $("#run-ctx-note");
    if (note) note.textContent = ctxNote($("#run-ctx").value);
  }

  function renderPlan() {
    const p = store.plan;
    if (!p) return;
    const m = p.model;
    $("#plan-summary").textContent =
      `${m.name} · ${m.size_gib} GiB（常驻权重 ${m.fixed_gib} GiB · 专家 ${m.experts_gib} GiB = `
      + `${m.expert_count} 个 × ${m.per_expert_mib} MiB · 文件侧 n-gram 表 ${m.ple_gib} GiB）`;

    const cards = p.cards || [];
    const gpuName = ((store.hw || {}).gpus || [])[0];
    const gpuCount = Number((p.hw || {}).gpu_count) || 1;
    const gpuLabel = $("#plan-gpu-label");
    if (gpuLabel) {
      gpuLabel.textContent = gpuCount > 1
        ? `显卡 × ${gpuCount}（${(p.hw || {}).gpu_mode || "peer"}）`
        : "显卡";
    }
    const cardNames = [...new Set(cards.map((c) => c.name).filter(Boolean))];
    $("#plan-gpu-name").textContent = cards.length > 1
      ? (cardNames.length === 1 ? `${cardNames[0]} × ${cards.length}` : cardNames.join(" + "))
      : ((cards[0] && cards[0].name) || (gpuName && gpuName.name) || "GPU");

    p.tiers.forEach((tier) => {
      const total = tier.total_gib || tier.used_gib || 1;
      const bar = $(`#tier-${tier.key}-bar`);
      const partsBox = $(`#tier-${tier.key}-parts`);
      const num = $(`#tier-${tier.key}-num`);
      num.textContent = tier.total_gib
        ? `${tier.used_gib.toFixed(2)} / ${tier.total_gib.toFixed(1)} GiB`
        : `${tier.used_gib.toFixed(2)} GiB`;
      if (tier.key === "disk") num.textContent += "（不占内存/显存）";
      const classes = SEG_CLASSES[tier.key] || [];
      bar.innerHTML = tier.parts.map((part, i) => {
        const pct = Math.max(0, Math.min(100, (part.gib / total) * 100));
        if (pct < 0.3) return "";
        return `<i class="${classes[i] || "seg-other"}" style="width:${pct}%" title="${escapeHtml(part.label)}"></i>`;
      }).join("");
      partsBox.innerHTML = tier.parts
        .filter((part) => part.gib > 0.004)
        .map((part) => {
          const idx = tier.parts.indexOf(part);
          const cls = classes[idx] || "seg-other";
          return `<span><em class="${cls}"></em>${escapeHtml(part.label)} · ${part.gib.toFixed(2)} GiB</span>`;
        }).join("")
        + (tier.note ? `<span class="tier-note">${escapeHtml(tier.note)}</span>` : "");
    });

    const cardBox = $("#tier-gpu-cards");
    if (cardBox) {
      if (cards.length > 1) {
        cardBox.hidden = false;
        cardBox.innerHTML = cards.map((c) => {
          const used = (c.used_gib === null || c.used_gib === undefined)
            ? `${Number(c.total_gib || 0).toFixed(1)} GiB`
            : `${Number(c.used_gib).toFixed(1)} / ${Number(c.total_gib).toFixed(1)} GiB`;
          const role = c.role_label || (c.role === "main" ? "主卡" : c.role) || "";
          return `<div class="gpu-card-row"><span class="gpu-card-name">GPU ${escapeHtml(String(c.index))}`
            + ` · ${escapeHtml(role)} · ${escapeHtml(c.name || "GPU")}</span><b>${escapeHtml(used)}</b></div>`;
        }).join("");
      } else {
        cardBox.hidden = true;
        cardBox.innerHTML = "";
      }
    }

    const v = p.verdict;
    const box = $("#plan-verdict");
    box.hidden = false;
    box.className = "plan-verdict " + v.level;
    box.innerHTML = `<b>${escapeHtml(v.title)}</b><div>${escapeHtml(v.message)}</div>`
      + (v.tips && v.tips.length
        ? `<ul>${v.tips.map((tip) => `<li>${escapeHtml(tip)}</li>`).join("")}</ul>` : "");
  }

  /* ---------------- 监测（硬件 + 引擎） ---------------- */
  let monitorTimer = null;
  const ensHistory = [];
  /* 六个硬件指标的折线图历史（后台每 3 秒采一次，切到监测页就有曲线） */
  const hwHistory = { cpu: [], mem: [], diskio: [], net: [], gpu: [], vram: [], gpuById: {} };
  let hwSampleAt = 0;
  const HW_SAMPLES = 120;

  function pushSample(key, value) {
    const arr = hwHistory[key];
    arr.push(Number.isFinite(value) ? value : 0);
    while (arr.length > HW_SAMPLES) arr.shift();
  }

  const HW_GPU_COLORS = ["--accent", "--warn", "--ok", "--seg-ram"];

  function gpuChartColor(i) {
    return cssVar(HW_GPU_COLORS[i % HW_GPU_COLORS.length], "#4176e6");
  }

  function gpuHistory(id) {
    const key = String(id);
    if (!hwHistory.gpuById[key]) hwHistory.gpuById[key] = { load: [], vram: [] };
    return hwHistory.gpuById[key];
  }

  function sampleHw(hw) {
    if (!hw) return;
    const now = Date.now();
    if (now - hwSampleAt < 900) return;
    hwSampleAt = now;
    pushSample("cpu", Number((hw.cpu || {}).usage) || 0);
    pushSample("mem", Number((hw.memory || {}).percent) || 0);
    const disk = hw.disk || {};
    pushSample("diskio", (Number(disk.read_mbps) || 0) + (Number(disk.write_mbps) || 0));
    const net = hw.net || {};
    pushSample("net", (Number(net.down_mbps) || 0) + (Number(net.up_mbps) || 0));
    const gpus = (hw.gpus || []).slice()
      .sort((a, b) => Number(a.index ?? 0) - Number(b.index ?? 0));
    const seen = new Set();
    gpus.forEach((g, i) => {
      const key = String(g.index ?? i);
      seen.add(key);
      const h = gpuHistory(key);
      h.load.push(Math.max(0, Math.min(100, Number(g.util) || 0)));
      h.vram.push((Number(g.vram_used_mib) || 0) / 1024);
      while (h.load.length > HW_SAMPLES) h.load.shift();
      while (h.vram.length > HW_SAMPLES) h.vram.shift();
    });
    Object.keys(hwHistory.gpuById).forEach((k) => {
      if (!seen.has(k)) delete hwHistory.gpuById[k];
    });
  }

  async function refreshHw() {
    const hw = await api("/api/hw");
    if (!hw || !hw.ok) return;
    store.hw = hw;
    sampleHw(hw);
    if (store.page === "monitor") renderMonitor();
    if (store.page === "run") renderGpuPicker(false);
  }

  function startMonitorLoop() {
    stopMonitorLoop();
    loadMonitor();
    monitorTimer = setInterval(() => {
      if (!document.hidden && store.page === "monitor") loadMonitor();
    }, 2000);
  }

  function stopMonitorLoop() {
    if (monitorTimer) clearInterval(monitorTimer);
    monitorTimer = null;
  }

  async function loadMonitor() {
    if (!store.hw) await refreshHw();
    const ens = await api("/api/engine-stats");
    if (ens && ens.ok) {
      store.ens = ens;
      const tps = (ens.metrics || {}).decode_tps || 0;
      if (tps > 0) {
        ensHistory.push(tps);
        if (ensHistory.length > 60) ensHistory.shift();
      }
    }
    renderMonitor();
  }

  /** 取翻译并替换 {name} 占位符 */
  function t(key, vars) {
    let out = key;
    try {
      if (window.I18N && typeof window.I18N.t === "function") {
        out = window.I18N.t(key) || key;
      }
    } catch (e) {
      out = key;
    }
    if (vars) {
      Object.keys(vars).forEach((name) => {
        out = out.split("{" + name + "}").join(String(vars[name]));
      });
    }
    return out;
  }

  function renderMonitor() {
    const hw = store.hw || {};
    const cpu = hw.cpu || {};
    const mem = hw.memory || {};
    const disk = hw.disk || {};
    const net = hw.net || {};
    const gpus = (hw.gpus || []).slice()
      .sort((a, b) => Number(a.index ?? 0) - Number(b.index ?? 0));

    if (cpu.usage !== undefined) {
      $("#hw-cpu").textContent = fmtNum(cpu.usage, 0);
      $("#hw-cpu-bar").style.width = Math.min(100, cpu.usage) + "%";
      $("#hw-cpu-meta").textContent = t("{c} 核 / {t} 线程", { c: cpu.cores || "?", t: cpu.threads || "?" });
      $("#hw-cpu-foot").textContent = `${cpu.name || "CPU"}${cpu.freq_mhz ? ` · 当前 ${cpu.freq_mhz} MHz` : ""}`;
    }

    if (mem.total) {
      $("#hw-mem").textContent = fmtNum(mem.percent, 0);
      $("#hw-mem-bar").style.width = Math.min(100, mem.percent || 0) + "%";
      $("#hw-mem-meta").textContent = fmtBytes(mem.total);
      const mods = (mem.modules || [])
        .map((m) => `${m.size_gib} GiB${m.speed ? ` ${m.speed} MT/s` : ""}`)
        .join(" + ");
      $("#hw-mem-foot").textContent = t("已用 {u} · 可用 {f}", {
        u: fmtBytes(mem.used), f: fmtBytes(mem.available),
      }) + (mods ? ` · ${mods}` : ` · ${t("内存条信息读取中…")}`);
    }

    if (disk.total) {
      $("#hw-disk").textContent = fmtNum(disk.percent, 0);
      $("#hw-disk-bar").style.width = Math.min(100, disk.percent || 0) + "%";
      $("#hw-disk-meta").textContent = disk.drive || "C:";
      $("#hw-disk-foot").textContent = t(
        "{u} 已用 / {t} · 剩余 {f} · 读 {r} MB/s · 写 {w} MB/s", {
          u: fmtBytes(disk.used), t: fmtBytes(disk.total), f: fmtBytes(disk.free),
          r: fmtNum(disk.read_mbps, 1), w: fmtNum(disk.write_mbps, 1),
        });
    }

    if (net.available === false) {
      $("#hw-net").textContent = "—";
      $("#hw-net-meta").textContent = "需要 psutil";
      $("#hw-net-foot").textContent = "装好 psutil 后这里会显示网卡吞吐";
    } else {
      const down = Number(net.down_mbps) || 0;
      const up = Number(net.up_mbps) || 0;
      const total = down + up;
      const peak = Math.max(...hwHistory.net, 0.05) * 1.15;
      $("#hw-net").textContent = total >= 1 ? total.toFixed(1) : total.toFixed(2);
      $("#hw-net-bar").style.width = Math.min(100, (total / peak) * 100) + "%";
      $("#hw-net-meta").textContent = t("↓ {d} · ↑ {u} MB/s", {
        d: down.toFixed(2), u: up.toFixed(2),
      });
      $("#hw-net-foot").textContent = t("累计 ↓ {d} · ↑ {u} · 峰值 {p} MB/s", {
        d: fmtBytes(net.total_down), u: fmtBytes(net.total_up), p: peak.toFixed(1),
      });
    }

    const loadBox = $("#hw-gpu-load-list");
    const vramBox = $("#hw-gpu-vram-list");
    if (gpus.length) {
      const allTotalGiB = gpus.reduce((sum, g) => sum + (Number(g.vram_total_mib) || 0) / 1024, 0);
      $("#hw-gpu-meta").textContent = gpus.length > 1
        ? t("{n} 张卡", { n: gpus.length })
        : (gpus[0].name || "GPU");
      $("#hw-vram-meta").textContent = gpus.length > 1
        ? t("合计 {x} GiB", { x: allTotalGiB.toFixed(1) })
        : t("总共 {x} GiB", { x: allTotalGiB.toFixed(1) });
      if (loadBox) {
        loadBox.innerHTML = gpus.map((g, i) => {
          const idx = g.index ?? i;
          const role = gpus.length > 1 ? (i === 0 ? "主卡" : (i === 1 ? "副卡" : t("卡 {n}", { n: i + 1 }))) : "";
          const cls = i === 0 ? "main" : (i === 1 ? "second" : "");
          const util = Math.max(0, Math.min(100, Number(g.util) || 0));
          const foot = t("{temp}°C · {pw}/{pl} W", {
            temp: fmtNum(g.temp_c, 0), pw: fmtNum(g.power_w, 0), pl: fmtNum(g.power_limit_w, 0),
          }) + (g.clock_mhz ? ` · ${g.clock_mhz} MHz` : "");
          return `<div class="hw-gpu-item ${cls}"><div class="hw-gpu-item-head">`
            + `<span class="hw-gpu-name"><i class="hw-gpu-dot" style="background:${gpuChartColor(i)}"></i>`
            + (role ? `<span class="ov-gpu-role">${escapeHtml(role)}</span>` : "")
            + `GPU ${escapeHtml(String(idx))} · ${escapeHtml(g.name || "NVIDIA GPU")}</span>`
            + `<b class="hw-gpu-val">${fmtNum(util, 0)}<i>%</i></b></div>`
            + `<div class="bar"><i style="width:${util}%;background:${gpuChartColor(i)}"></i></div>`
            + `<div class="hw-gpu-sub">${escapeHtml(foot)}</div></div>`;
        }).join("");
      }
      if (vramBox) {
        vramBox.innerHTML = gpus.map((g, i) => {
          const idx = g.index ?? i;
          const role = gpus.length > 1 ? (i === 0 ? "主卡" : (i === 1 ? "副卡" : t("卡 {n}", { n: i + 1 }))) : "";
          const cls = i === 0 ? "main" : (i === 1 ? "second" : "");
          const totalGiB = (Number(g.vram_total_mib) || 0) / 1024;
          const usedGiB = (Number(g.vram_used_mib) || 0) / 1024;
          const pct = totalGiB ? Math.min(100, (usedGiB / totalGiB) * 100) : 0;
          const foot = t("空闲 {f} GiB · 占用 {p}%", {
            f: Math.max(totalGiB - usedGiB, 0).toFixed(1), p: pct.toFixed(0),
          });
          return `<div class="hw-gpu-item ${cls}"><div class="hw-gpu-item-head">`
            + `<span class="hw-gpu-name"><i class="hw-gpu-dot" style="background:${gpuChartColor(i)}"></i>`
            + (role ? `<span class="ov-gpu-role">${escapeHtml(role)}</span>` : "")
            + `GPU ${escapeHtml(String(idx))} · ${escapeHtml(g.name || "NVIDIA GPU")}</span>`
            + `<b class="hw-gpu-val">${usedGiB.toFixed(1)}<i> / ${totalGiB.toFixed(1)} GiB</i></b></div>`
            + `<div class="bar"><i style="width:${pct}%;background:${gpuChartColor(i)}"></i></div>`
            + `<div class="hw-gpu-sub">${escapeHtml(foot)}</div></div>`;
        }).join("");
      }
    } else {
      $("#hw-gpu-meta").textContent = "未检测到 NVIDIA 显卡";
      $("#hw-vram-meta").textContent = "未检测到 NVIDIA 显卡";
      if (loadBox) loadBox.innerHTML = '<div class="meter-foot">—</div>';
      if (vramBox) vramBox.innerHTML = '<div class="meter-foot">—</div>';
    }
    drawHwCharts(hw);

    renderEngineStats();
    renderExpertMap();
    renderMachine();
  }


  /* ---------------- 专家图（引擎 /metrics 的 experts_map） ---------------- */
  const EXP_TIERS = [
    { key: "t0", name: "显存" },
    { key: "t1", name: "Peer" },
    { key: "t2", name: "内存" },
    { key: "t3", name: "SSD" },
  ];

  function expColor(key) {
    return cssVar(`--exp-${key}`, "#64748b");
  }

  function renderExpertMap() {
    const cv = $("#exp-map");
    if (!cv) return;
    const ens = store.ens || {};
    const map = ens.experts_map || {};
    const tier = map.tier || [];
    const routed = map.routed || [];
    const legend = $("#exp-legend");
    const meta = $("#exp-meta");
    const foot = $("#exp-foot");
    const ctx = cv.getContext("2d");

    if (!tier.length) {
      cv.width = cv.clientWidth || 600;
      cv.height = 220;
      ctx.clearRect(0, 0, cv.width, cv.height);
      if (legend) legend.innerHTML = "";
      if (meta) meta.textContent = "—";
      if (foot) {
        foot.textContent = ens.running
          ? t("引擎还没采样到专家位置，发一次请求后就有了。")
          : t("引擎没在运行：到「运行」里启动后这里会显示每个专家住在哪一层。");
      }
      return;
    }

    const counts = [0, 0, 0, 0];
    tier.forEach((v) => { counts[Math.min(3, Math.max(0, v | 0))] += 1; });
    const shown = tier.length;
    const total = map.total || shown;
    if (meta) meta.textContent = t("{s} / {t} 个专家", { s: shown.toLocaleString(), t: total.toLocaleString() });
    if (legend) {
      legend.innerHTML = EXP_TIERS
        .map((t, i) => (counts[i] ? `<span class="exp-leg"><i style="background:${expColor(t.key)}"></i>${t.name} <b>${counts[i].toLocaleString()}</b></span>` : ""))
        .join("");
    }

    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth || 900;
    const h = 220;
    cv.width = Math.round(w * dpr);
    cv.height = Math.round(h * dpr);
    cv.style.height = h + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    // 找一组列/行，让格子尽量大
    const n = shown;
    let cols = n, rows = 1, cell = 0;
    for (let r = 4; r <= 72; r += 1) {
      const c = Math.ceil(n / r);
      const size = Math.min(w / c, h / r);
      if (size > cell) { cols = c; rows = r; cell = size; }
    }
    cell = Math.min(cell, 26);                       // 专家少的时候别把格子画成大方块
    const gap = cell > 8 ? 1.5 : cell > 5 ? 1 : 0.5;
    const gridW = cols * cell;
    const gridH = rows * cell;
    const ox = (w - gridW) / 2;
    const oy = (h - gridH) / 2;

    const colors = EXP_TIERS.map((t) => expColor(t.key));
    for (let i = 0; i < n; i += 1) {
      const t = Math.min(3, Math.max(0, tier[i] | 0));
      const hot = (routed[i] || 0) > 0;
      const x = ox + (i % cols) * cell;
      const y = oy + Math.floor(i / cols) * cell;
      ctx.globalAlpha = hot ? 1 : t === 0 ? 0.85 : 0.5;
      ctx.fillStyle = colors[t];
      ctx.fillRect(x, y, cell - gap, cell - gap);
      if (hot && t >= 2) {                    // 最近落到了内存/SSD：标一圈
        ctx.globalAlpha = 1;
        ctx.strokeStyle = expColor("t3");
        ctx.lineWidth = 1;
        ctx.strokeRect(x + 0.5, y + 0.5, cell - gap - 1, cell - gap - 1);
      }
    }
    ctx.globalAlpha = 1;

    const hotCount = routed.reduce((a, v) => a + (v > 0 ? 1 : 0), 0);
    if (foot) {
      foot.textContent = t(
        "每个格子是一个专家；亮的是最近 {w} 秒被用到的（{hot} 个），橙色描边表示落在内存或 SSD 上。采样 {s} / {t}。",
        { w: map.window_s || 1, hot: hotCount, s: shown.toLocaleString(), t: total.toLocaleString() });
    }
  }

  function renderEngineStats() {
    const ens = store.ens || {};
    const m = ens.metrics || {};
    const live = ens.status || {};
    const running = !!ens.running;
    $("#ens-state").textContent = running ? "运行中" : "未运行";

    if (!running) {
      ["ens-decode", "ens-prefill", "ens-draft", "ens-prefix", "ens-slots", "ens-tokens"].forEach((id) => {
        $(`#${id}`).textContent = "—";
      });
      $("#ens-foot").textContent = "引擎没在运行：到「运行」里启动。";
      drawEnsSpark([]);
      return;
    }

    $("#ens-decode").textContent = `${fmtNum(m.decode_tps, 0)} tok/s`;
    $("#ens-prefill").textContent = `${fmtNum(m.prefill_tps, 0)} tok/s`;
    $("#ens-draft").textContent = m.draft_total
      ? `${Math.round((100 * (m.draft_ok || 0)) / m.draft_total)}%（${m.draft_ok || 0}/${m.draft_total}）`
      : "—";
    $("#ens-prefix").textContent = m.prefix_hit ? `${fmtNum(m.prefix_hit, 0)}%` : "—";
    $("#ens-slots").textContent = `${m.running || 0} / ${m.waiting || 0}`;
    $("#ens-tokens").textContent = (m.gen_tokens_total || 0).toLocaleString();

    const ctx = (live.context || {}).max_positions || m.max_context || 0;
    const uptime = (store.engine || {}).uptime || live.uptime_s || 0;
    const parts = [
      t("请求 {n} 次", { n: m.requests_total || 0 }),
      m.avg_latency_s ? t("平均 {v} s", { v: fmtNum(m.avg_latency_s, 2) }) : "",
      ctx ? t("上下文上限 {n}", { n: Number(ctx).toLocaleString() }) : "",
      m.expert_slots ? t("专家槽 {n}", { n: m.expert_slots }) : "",
      uptime ? t("已运行 {t}", { t: fmtUptime(uptime) }) : "",
      live.model ? t("模型 {m}", { m: live.model }) : "",
    ].filter(Boolean);
    $("#ens-foot").textContent = parts.join(" · ");
    drawEnsSpark(ensHistory);
  }

  function drawEnsSpark(values) {
    const cv = $("#ens-spark");
    if (!cv || !cv.getContext) return;
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth || 600;
    const h = 72;
    cv.width = w * dpr;
    cv.height = h * dpr;
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.strokeStyle = cssVar("--line", "#e7dfd3");
    ctx.lineWidth = 1;
    for (let i = 1; i <= 2; i++) {
      const y = (h / 3) * i;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }
    if (!values.length) {
      ctx.fillStyle = cssVar("--muted-2", "#b3a89c");
      ctx.font = "11px system-ui";
      ctx.fillText(window.I18N
      ? window.I18N.t("还没有解码采样（发一个请求后开始记录）")
      : "还没有解码采样（发一个请求后开始记录）", 4, h / 2 + 4);
      return;
    }
    const max = Math.max(...values, 1) * 1.15;
    const step = w / Math.max(values.length - 1, 1);
    ctx.beginPath();
    values.forEach((v, i) => {
      const x = i * step;
      const y = h - (v / max) * (h - 6) - 3;
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    });
    ctx.strokeStyle = cssVar("--accent", "#4176e6");
    ctx.lineWidth = 1.8;
    ctx.lineJoin = "round";
    ctx.stroke();
    ctx.lineTo(w, h);
    ctx.lineTo(0, h);
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, cssVar("--accent-soft", "rgba(65,118,230,.18)"));
    grad.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = grad;
    ctx.fill();
  }

  /** 通用折线图：网格 + 渐变填充 + 末值点 + 顶部刻度 */
  function drawLineChart(cv, values, opts) {
    if (!cv || !cv.getContext) return;
    const o = opts || {};
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth || 600;
    const h = cv.clientHeight || 64;
    cv.width = w * dpr;
    cv.height = h * dpr;
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    const color = o.color || cssVar("--accent", "#4176e6");
    const max = o.max || Math.max(...values, 1) * 1.15;

    ctx.strokeStyle = cssVar("--line", "#e7dfd3");
    ctx.lineWidth = 1;
    for (let i = 1; i <= 3; i++) {
      const y = Math.round((h - 2) * (i / 4)) + 1;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }

    if (!values.length) {
      ctx.fillStyle = cssVar("--muted-2", "#b3a89c");
      ctx.font = "11px system-ui";
      ctx.fillText(window.I18N ? window.I18N.t("等待采样…") : "等待采样…", 4, h / 2 + 4);
      return;
    }

    const step = w / Math.max(values.length - 1, 1);
    const pt = (v, i) => [i * step, h - 2 - Math.min(v / max, 1) * (h - 10)];
    ctx.beginPath();
    values.forEach((v, i) => {
      const [x, y] = pt(v, i);
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    });
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.8;
    ctx.lineJoin = "round";
    ctx.stroke();

    const [lx, ly] = pt(values[values.length - 1], values.length - 1);
    ctx.lineTo(lx, h);
    ctx.lineTo(0, h);
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, color + "22");
    grad.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = grad;
    ctx.fill();

    ctx.beginPath();
    ctx.arc(lx, ly, 2.6, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();

    ctx.fillStyle = cssVar("--muted-2", "#b3a89c");
    ctx.font = "10px system-ui";
    const label = o.maxLabel || (o.unit === "%" ? "100%" : `${Number(max).toFixed(1)}${o.unit || ""}`);
    ctx.fillText(label, 4, 10);
  }

  /** 多张 GPU 的叠加曲线：同一时间轴，每张卡一种颜色。 */
  function drawMultiLineChart(cv, seriesList, opts) {
    if (!cv || !cv.getContext) return;
    const list = (seriesList || []).filter((s) => s && Array.isArray(s.values));
    if (list.length === 1) {
      drawLineChart(cv, list[0].values, Object.assign({}, opts || {}, { color: list[0].color }));
      return;
    }
    const o = opts || {};
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth || 600;
    const h = cv.clientHeight || 64;
    cv.width = w * dpr;
    cv.height = h * dpr;
    const ctx = cv.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const all = list.flatMap((s) => s.values);
    const max = o.max || Math.max(...all, 1) * 1.15;

    ctx.strokeStyle = cssVar("--line", "#e7dfd3");
    ctx.lineWidth = 1;
    for (let i = 1; i <= 3; i++) {
      const y = Math.round((h - 2) * (i / 4)) + 1;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }
    if (!all.length) {
      ctx.fillStyle = cssVar("--muted-2", "#b3a89c");
      ctx.font = "11px system-ui";
      ctx.fillText(window.I18N ? window.I18N.t("等待采样…") : "等待采样…", 4, h / 2 + 4);
      return;
    }

    const n = Math.max(...list.map((s) => s.values.length), 1);
    const step = w / Math.max(n - 1, 1);
    list.forEach((s) => {
      if (!s.values.length) return;
      ctx.beginPath();
      s.values.forEach((v, i) => {
        const x = i * step;
        const y = h - 2 - Math.min(v / max, 1) * (h - 10);
        i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
      });
      ctx.strokeStyle = s.color;
      ctx.lineWidth = 1.8;
      ctx.lineJoin = "round";
      ctx.stroke();
      const last = s.values[s.values.length - 1];
      const lx = (s.values.length - 1) * step;
      const ly = h - 2 - Math.min(last / max, 1) * (h - 10);
      ctx.beginPath();
      ctx.arc(lx, ly, 2.6, 0, Math.PI * 2);
      ctx.fillStyle = s.color;
      ctx.fill();
    });

    ctx.font = "10px system-ui";
    const label = o.maxLabel || (o.unit === "%" ? "100%" : `${Number(max).toFixed(1)}${o.unit || ""}`);
    ctx.textAlign = "left";
    ctx.fillStyle = cssVar("--muted-2", "#b3a89c");
    ctx.fillText(label, 4, 10);
    let lx = w - 4;
    ctx.textAlign = "right";
    for (let i = list.length - 1; i >= 0; i -= 1) {
      const name = list[i].name || "";
      if (!name) continue;
      ctx.fillStyle = list[i].color;
      ctx.fillText(name, lx, 10);
      lx -= ctx.measureText(name).width + 10;
    }
    ctx.textAlign = "left";
  }

  function drawHwCharts(hw) {
    const gpus = ((hw || {}).gpus || []).slice()
      .sort((a, b) => Number(a.index ?? 0) - Number(b.index ?? 0));
    const totalGiB = Math.max(...gpus.map((g) => (Number(g.vram_total_mib) || 0) / 1024), 0);
    const netPeak = Math.max(Math.max(...hwHistory.net, 0.05) * 1.15, 0.1);
    const accent = cssVar("--accent", "#4176e6");
    const okColor = cssVar("--ok", "#22c55e");
    const warnColor = cssVar("--warn", "#f59e0b");

    drawLineChart($("#cpu-chart"), hwHistory.cpu, {
      max: 100, unit: "%", color: accent, maxLabel: "100%",
    });
    drawLineChart($("#mem-chart"), hwHistory.mem, {
      max: 100, unit: "%", color: okColor, maxLabel: "100%",
    });
    const diskPeak = Math.max(Math.max(...hwHistory.diskio, 0.2) * 1.15, 0.2);
    drawLineChart($("#disk-chart"), hwHistory.diskio, {
      max: diskPeak, unit: " MB/s", color: warnColor,
      maxLabel: `${diskPeak.toFixed(1)} MB/s`,
    });
    drawLineChart($("#net-chart"), hwHistory.net, {
      max: netPeak, unit: " MB/s", color: accent,
      maxLabel: `${netPeak.toFixed(1)} MB/s`,
    });
    const loadSeries = gpus.map((g, i) => ({
      name: `GPU ${g.index ?? i}`, color: gpuChartColor(i),
      values: gpuHistory(g.index ?? i).load,
    }));
    const vramSeries = gpus.map((g, i) => ({
      name: `GPU ${g.index ?? i}`, color: gpuChartColor(i),
      values: gpuHistory(g.index ?? i).vram,
    }));
    drawMultiLineChart($("#gpu-load-chart"), loadSeries, {
      max: 100, unit: "%", maxLabel: "100%",
    });
    if (totalGiB > 0) {
      drawMultiLineChart($("#gpu-vram-chart"), vramSeries, {
        max: totalGiB, unit: " GiB",
        maxLabel: `${totalGiB.toFixed(1)} GiB`,
      });
    } else {
      drawMultiLineChart($("#gpu-vram-chart"), [], { max: 1, unit: " GiB", maxLabel: "—" });
    }
  }

  function renderMachine() {
    const hw = store.hw || {};
    const cpu = hw.cpu || {};
    const mem = hw.memory || {};
    const gpus = (hw.gpus || []).slice()
      .sort((a, b) => Number(a.index ?? 0) - Number(b.index ?? 0));
    const mods = (mem.modules || []).map((m) => `${m.size_gib} GiB${m.speed ? ` / ${m.speed} MT/s` : ""}`).join("，");
    const gpuRows = gpus.length
      ? gpus.map((g, i) => {
        const role = gpus.length > 1 ? (i === 0 ? "主卡" : (i === 1 ? "副卡" : t("卡 {n}", { n: i + 1 }))) : "";
        return [
          gpus.length > 1 ? t("显卡 {n}", { n: g.index ?? i }) : "显卡",
          `${role ? role + " · " : ""}${g.name || "NVIDIA GPU"} · ${g.vram_total_mib} MiB`,
        ];
      })
      : [["显卡", "未检测到"]];
    const rows = [
      ["CPU", `${cpu.name || "—"} · ${cpu.cores || "?"} 核 ${cpu.threads || "?"} 线程`],
      ["内存", `${fmtBytes(mem.total)}${mods ? ` · ${mods}` : ""}`],
      ...gpuRows,
      ["磁盘", `${(hw.disk || {}).drive || "C:"} · ${fmtBytes((hw.disk || {}).total)}`],
    ];
    $("#dt-machine").innerHTML = rows
      .map(([k, v]) => `<div class="kv"><span>${k}</span><b>${escapeHtml(String(v))}</b></div>`)
      .join("");
  }

  async function scanPaths() {
    const btn = $("#st-scan");
    if (!btn) return;
    btn.disabled = true;
    btn.textContent = "扫描中…";
    try {
      const data = await api("/api/scan-paths");
      renderScanResult(data);
    } catch (err) {
      toast("扫描失败：" + err, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "扫描路径";
    }
  }

  function renderScanResult(data) {
    const box = $("#scan-result");
    if (!box) return;
    const rows = (data && data.paths) || [];
    if (!rows.length) { box.hidden = true; return; }
    box.hidden = false;
    box.innerHTML = rows.map((r) => `
      <div class="scan-row">
        <span class="dot ${r.ok ? "dot-loaded" : (r.exists ? "dot-starting" : "dot-error")}" style="margin-top:5px"></span>
        <span class="scan-kind">${escapeHtml(r.kind)}</span>
        <span class="scan-main">
          <div class="scan-path">${escapeHtml(r.path || "")}</div>
          <div class="scan-detail">${escapeHtml(r.detail || "")}</div>
        </span>
      </div>`).join("");
  }

  async function loadDetect() {
    const model = store.settings.last_model || "";
    const data = await api("/api/detect?model=" + encodeURIComponent(model));
    if (!data.ok) return;
    store.detect = data;
    $("#dt-ok").textContent = data.summary.ok;
    $("#dt-warn").textContent = data.summary.warn;
    $("#dt-fail").textContent = data.summary.fail;
    $("#dt-at").textContent = new Date().toLocaleTimeString("zh-CN", { hour12: false });

    const wrap = $("#dt-items");
    wrap.innerHTML = "";
    data.items.forEach((item) => {
      const div = document.createElement("div");
      div.className = "item";
      const cls = { ok: "dot-loaded", warn: "dot-starting", fail: "dot-error", info: "dot-idle" }[item.status] || "dot-idle";
      div.innerHTML = `
        <span class="dot ${cls}"></span>
        <div class="item-main">
          <div class="item-title">${escapeHtml(item.title)}</div>
          <div class="item-detail">${escapeHtml(item.detail || "")}</div>
          ${item.hint && item.status !== "ok" && item.status !== "info"
            ? `<div class="item-hint">${escapeHtml(item.hint)}</div>` : ""}
        </div>`;
      if (item.action) {
        const actBtn = document.createElement("button");
        actBtn.className = "btn small primary item-action";
        actBtn.textContent = item.action.label || "修复";
        actBtn.addEventListener("click", () => runDetectAction(item.action, actBtn));
        div.appendChild(actBtn);
      }
      wrap.appendChild(div);
    });
  }

  let fixTimer = null;

  async function runDetectAction(action, btn) {
    if (!action) return;
    if (action.kind === "page") { go(action.page || "engines"); return; }
    if (action.target === "cuda") {
      if (!window.confirm("安装 CUDA 13 工具包约 3 GB，可能需要几分钟，继续？")) return;
    }
    if (btn) btn.disabled = true;
    const res = await api("/api/fix/run", { target: action.target });
    if (!res.ok) { toast(res.error || "启动修复失败", true); if (btn) btn.disabled = false; return; }
    const box = $("#fix-box");
    if (box) box.hidden = false;
    const title = $("#fix-title");
    if (title) title.textContent = action.target === "cuda" ? "正在修复 CUDA 环境" : "正在修复 Python 依赖";
    const bar = $("#fix-bar");
    if (bar) bar.style.width = "0%";
    const pct = $("#fix-pct");
    if (pct) pct.textContent = "0%";
    const status = $("#fix-status");
    if (status) status.textContent = "准备中";
    if (fixTimer) clearInterval(fixTimer);
    fixTimer = setInterval(pollFix, 1200);
    await pollFix();
  }

  async function pollFix() {
    const st = await api("/api/fix/status");
    if (!st || !st.ok) return;
    const log = $("#fix-log");
    if (log) log.textContent = (st.log || []).join("\n");
    const pctNum = Math.max(0, Math.min(100, Number(st.progress) || 0));
    const bar = $("#fix-bar");
    if (bar) bar.style.width = `${pctNum}%`;
    const pct = $("#fix-pct");
    if (pct) pct.textContent = `${pctNum}%`;
    const status = $("#fix-status");
    if (status) status.textContent = st.status || (st.phase === "done" ? "完成" : "进行中");
    const title = $("#fix-title");
    if (title) {
      title.textContent = st.phase === "done" ? "修复完成"
        : st.phase === "error" ? "修复失败"
        : "正在修复…";
    }
    if (!st.running) {
      if (fixTimer) { clearInterval(fixTimer); fixTimer = null; }
      toast(st.phase === "done" ? "修复完成" : (st.error || "修复失败"), st.phase !== "done");
      await loadDetect();
    }
  }

  async function testRequest() {
    const btn = $("#dt-test");
    btn.disabled = true;
    btn.textContent = "请求中…";
    try {
      const data = await api("/api/detect/test", {});
      const box = $("#dt-test-body");
      box.hidden = false;
      const r = data.result || {};
      box.innerHTML = r.ok
        ? `<div class="big">${fmtNum(r.tps, 1)} tok/s · ${r.seconds}s</div>
           <div class="hint">prompt ${r.prompt_tokens} tokens · 生成 ${r.completion_tokens} tokens · finish=${escapeHtml(r.finish || "-")}</div>
           <div class="quote">${escapeHtml(r.text || "（空回复）")}</div>`
        : `<div class="big" style="color:var(--fail)">失败</div><div class="hint">${escapeHtml(r.error || "未知错误")}</div>`;
    } finally {
      btn.disabled = false;
      btn.textContent = "测试请求";
    }
  }

  /* ---------------- 设置 ---------------- */
  function fillSettings() {
    const s = store.settings;
    // 只看「状态有没有拿到」，不能因为 engine_dir 为空就当成没加载完：
    // 没装引擎时其它设置也要能改、能保存
    if (!s || typeof s !== "object" || !Object.keys(s).length) {
      store.settingsFilled = false;
      return;
    }
    store.settingsFilled = true;
    $("#st-engine").value = s.engine_dir || "";
    const winSelect = $("#st-window-mode");
    if (winSelect) winSelect.value = s.window_mode || "webview";
    api("/api/window").then((info) => {
      const hint = $("#st-window-state");
      if (!hint) return;
      hint.textContent = info.available
        ? t("WebView2 {version} 已就绪", { version: info.webview2 })
        : t("未检测到 WebView2，将回退 Edge");
    }).catch(() => {});
    $("#st-watchdog").value = s.watchdog_seconds ?? 45;
    const closeSelect = $("#st-close-action");
    if (closeSelect) closeSelect.value = s.window_close_action || "ask";
    $("#st-autostart").checked = !!s.autostart;
    $("#st-autostart-hidden").checked = s.autostart_hidden !== false;
    $("#st-autostart-hidden").disabled = !s.autostart;
    $("#st-web-lan").checked = !!s.web_lan;
    $("#st-web-token").value = s.web_token || "";
    const engRootInput = $("#st-engine-root");
    if (engRootInput && !engRootInput.matches(":focus")) engRootInput.value = s.engine_root || "";
    const engRootHint = $("#st-eng-root-hint");
    if (engRootHint) engRootHint.textContent = s.engine_root || t("默认：工作区\\engines");
    $("#st-model-source").value = s.model_source || "huggingface";
    $("#st-ms-token").value = s.modelscope_token || "";
    $("#st-src-state").textContent = (s.model_source === "modelscope" ? "魔搭" : "HuggingFace")
      + (s.model_source === "modelscope" && !s.modelscope_token ? " · 缺令牌" : "");
    const authState = $("#st-auth-state");
    if (authState) {
      const fails = s.login_max_fails ?? 5;
      const lock = s.login_lock_minutes ?? 30;
      authState.textContent = (s.password_set ? "密码已设置" : "未设密码（外部访问会被拒绝）")
        + ` · 失败 ${fails} 次锁 ${lock} 分钟`;
    }
    const authUser = $("#st-auth-user");
    if (authUser && !authUser.matches(":focus")) authUser.value = s.auth_user || "admin";
    const localeSel = $("#st-locale");
    if (localeSel) localeSel.value = s.locale || "auto";
    const authFails = $("#st-auth-fails");
    if (authFails && !authFails.matches(":focus")) authFails.value = s.login_max_fails ?? 5;
    const authLock = $("#st-auth-lock");
    if (authLock && !authLock.matches(":focus")) authLock.value = s.login_lock_minutes ?? 30;
    applyTheme();
    renderWebState();
    fillAutoModelSelect(s.auto_model || "");
    renderAutostartState();
    renderDirs();
  }

  function fillAutoModelSelect(selected) {
    const sel = $("#st-auto-model");
    if (!sel) return;
    sel.innerHTML = "";
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "不自动运行";
    sel.appendChild(none);
    (store.models || []).forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m.path;
      opt.textContent = m.name + (m.valid ? "" : "（无效）");
      if (m.path === selected) opt.selected = true;
      sel.appendChild(opt);
    });
    if (selected && !store.models.some((m) => m.path === selected)) {
      const missing = document.createElement("option");
      missing.value = selected;
      missing.textContent = selected.split("\\").pop().replace(/\.basalt$/i, "") + "（已不在列表）";
      missing.selected = true;
      sel.appendChild(missing);
    }
    sel.value = selected || "";
  }

  function renderWebState() {
    const web = store.web || {};
    const el = $("#st-web-state");
    if (!el) return;
    el.textContent = web.lan ? "已开启" : "未开启";
    const uiPort = web.port || 8799;
    const local = $("#st-web-local");
    if (local) local.textContent = `http://127.0.0.1:${uiPort}/`;
    const urls = $("#st-web-urls");
    if (urls) {
      urls.textContent = web.lan && (web.urls || []).length
        ? web.urls.join("   ")
        : "（未开启：只有本机 127.0.0.1 能打开）";
    }
  }

  function renderAutostartState() {    const info = store.autostartInfo || {};
    const el = $("#st-autostart-state");
    if (!el) return;
    if (info.enabled) {
      el.textContent = "注册表已登记开机自启";
      el.title = info.command || "";
    } else {
      el.textContent = store.settings.autostart ? "设置里开了，注册表还没写入" : "未登记开机自启";
      el.title = "";
    }
  }

  function renderDirs() {
    const wrap = $("#st-dirs");
    wrap.innerHTML = "";
    (store.settings.models_dirs || []).forEach((dir, i) => {
      const div = document.createElement("div");
      div.className = "dir-item";
      div.innerHTML = `<code>${escapeHtml(dir)}</code><button class="mini" data-i="${i}">删除</button>`;
      div.querySelector("button").addEventListener("click", () => {
        store.settings.models_dirs.splice(i, 1);
        renderDirs();
      });
      wrap.appendChild(div);
    });
    if (!(store.settings.models_dirs || []).length) {
      wrap.innerHTML = `<div class="hint">（还没有模型目录）</div>`;
    }
  }

  async function saveSettings() {
    if (!store.settingsFilled) fillSettings();     // 可能是守卫错过了一次填充
    if (!store.settingsFilled) {
      toast("设置还没加载完，稍等一下再保存", true);
      return;
    }
    const settings = {
      engine_dir: $("#st-engine").value.trim(),
      window_mode: $("#st-window-mode") ? $("#st-window-mode").value : (store.settings || {}).window_mode || "webview",
      window_close_action: $("#st-close-action") ? $("#st-close-action").value : ((store.settings || {}).window_close_action || "ask"),
      watchdog_seconds: Number($("#st-watchdog").value) || 0,
      models_dirs: store.settings.models_dirs || [],
      autostart: $("#st-autostart").checked,
      autostart_hidden: $("#st-autostart-hidden").checked,
      auto_model: $("#st-auto-model").value || "",
      model_source: $("#st-model-source").value,
      modelscope_token: $("#st-ms-token").value.trim(),
    };
    const res = await api("/api/settings", { settings });
    if (res.ok) {
      store.settings = res.settings;
      store.autostartInfo = { enabled: !!res.autostart, command: (store.autostartInfo || {}).command || "" };
      toast("已保存");
      fillSettings();
      await poll();
    } else {
      toast(res.error || "保存失败", true);
    }
  }


  let settingsSaveTimer = null;
  function scheduleSettingsSave() {
    if (settingsSaveTimer) clearTimeout(settingsSaveTimer);
    settingsSaveTimer = setTimeout(() => saveSettings(), 500);
  }

  /* ---------------- 事件绑定 ---------------- */
  /* ---------------- 引擎管理 ---------------- */
  let engPollTimer = null;

  function engCmp(a, b) {
    const pa = String(a || "0").split(".").map((x) => parseInt(x, 10) || 0);
    const pb = String(b || "0").split(".").map((x) => parseInt(x, 10) || 0);
    for (let i = 0; i < 3; i += 1) {
      if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) - (pb[i] || 0);
    }
    return 0;
  }

  async function loadEngines() {
    const data = await api("/api/engines");
    if (!data.ok) return;
    store.engines = data;
    renderEngines();
    renderEngDownload();
  }

  function renderEngines() {
    const d = store.engines || {};
    const list = d.engines || [];
    const active = d.active || {};
    const upd = d.update || {};
    const s = store.settings || {};

    $("#eng-cur-name").textContent = active.valid ? active.name : "未选择引擎";
    $("#eng-cur-meta").textContent = active.valid
      ? `v${active.version} · ${active.size_mb} MB`
      : "到下面的列表里选一个，或下载一个新版本";
    $("#eng-cur-path").textContent = active.path || "";
    const phase = (store.engine || {}).phase || "idle";
    $("#eng-cur-badge").textContent = ["loaded", "external"].includes(phase) ? "运行中"
      : (phase === "starting" || phase === "ready" ? "加载中" : "");

    const body = $("#eng-body");
    body.innerHTML = "";
    $("#eng-empty").hidden = list.length > 0;
    $("#eng-count").textContent = list.length ? `${list.length} 个版本` : "—";
    const unhide = $("#eng-unhide");
    if (unhide) { unhide.hidden = !(d.hidden > 0); unhide.textContent = `恢复已移除的引擎（${d.hidden || 0}）`; }
    list.forEach((row) => {
      const tr = document.createElement("tr");
      const tags = [
        row.active ? '<span class="tag ok">当前</span>' : "",
        row.newest ? '<span class="tag">最新</span>' : "",
        row.valid ? "" : `<span class="tag bad">无效</span>`,
      ].join(" ");
      const canDelete = row.in_repo && !row.active;
      tr.innerHTML = `
        <td><div class="name">v${escapeHtml(row.version || "?")}</div>${row.valid ? "" : `<div class="path" style="color:var(--fail)">${escapeHtml(row.error || "")}</div>`}</td>
        <td><div class="path" title="${escapeHtml(row.path)}">${escapeHtml(row.path)}</div></td>
        <td>${row.size_mb ? row.size_mb + " MB" : "—"}</td>
        <td>${tags}</td>
        <td class="right"><div class="row-actions">
          ${row.active ? "" : `<button class="mini" data-act="activate" data-path="${escapeHtml(row.path)}">设为当前</button>`}
          <button class="mini" data-act="reveal" data-path="${escapeHtml(row.path)}">打开目录</button>
          <button class="mini" data-act="remove" data-path="${escapeHtml(row.path)}">移除</button>
        </div></td>`;
      body.appendChild(tr);
    });
    body.querySelectorAll("button[data-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const act = btn.dataset.act;
        if (act === "activate") { await activateEngine(btn.dataset.path); }
        else if (act === "reveal") { await api("/api/engines/reveal", { path: btn.dataset.path }); }
        else if (act === "remove") { openRemoveDialog(btn.dataset.path); }
      });
    });

    const mirror = $("#eng-mirror");
    if (mirror && !mirror.options.length) {
      (d.mirrors || []).forEach((m) => {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.label;
        mirror.appendChild(opt);
      });
    }
    if (mirror) mirror.value = s.engine_mirror || "direct";
    $("#eng-auto").value = s.engine_auto_check === false ? "0" : "1";
    $("#eng-pre").value = s.engine_include_prerelease ? "1" : "0";

    const latest = upd.latest || {};
    const installedMax = list.reduce((acc, r) => (engCmp(r.version, acc) > 0 ? r.version : acc), "0");
    const newer = latest.version ? engCmp(latest.version, installedMax) > 0 : false;
    $("#eng-upd-at").textContent = upd.checked_at ? `上次检查 ${upd.checked_at}` : "—";
    if (upd.error) {
      $("#eng-upd-text").textContent = upd.error;
    } else if (!latest.version) {
      $("#eng-upd-text").textContent = "还没有检查过更新。";
    } else if (newer) {
      $("#eng-upd-text").textContent =
        `发现新版本 v${latest.version}（${(latest.published_at || "").slice(0, 10)}），当前最高 v${installedMax === "0" ? "未安装" : installedMax}。`;
    } else {
      $("#eng-upd-text").textContent = `已是最新版本 v${latest.version}。`;
    }
    $("#eng-download").hidden = !newer;
    $("#eng-download").dataset.version = latest.version || "";
    $("#eng-release").hidden = !latest.html_url;
    $("#eng-release").dataset.url = latest.html_url || "";
  }

  function renderEngDownload() {
    const dl = (store.engines || {}).download || {};
    const wrap = $("#eng-dl-wrap");
    const bar = $("#eng-dl-bar");
    const text = $("#eng-dl-text");
    const show = dl.running || ["done", "error", "cancelled"].includes(dl.phase);
    wrap.hidden = !show;
    text.hidden = !show;
    const cancel = $("#eng-cancel");
    if (cancel) { cancel.hidden = !dl.running; cancel.disabled = dl.phase === "cancelling"; }
    if (!show) return;
    const pct = dl.total ? Math.min(100, Math.round((dl.done / dl.total) * 100)) : 0;
    bar.style.width = `${dl.running ? pct : 100}%`;
    if (dl.phase === "cancelling") {
      text.textContent = "正在取消…";
      bar.style.width = `${pct}%`;
    } else if (dl.phase === "download") {
      const mb = (n) => (n / 1024 / 1024).toFixed(1);
      text.textContent = `下载中 ${pct}% · ${mb(dl.done)} / ${mb(dl.total)} MB · ${mb(dl.speed)} MB/s`;
    } else if (dl.phase === "install") {
      text.textContent = "下载完成，正在解压安装…";
    } else if (dl.phase === "done") {
      text.textContent = dl.message || "已安装";
    } else if (dl.phase === "cancelled") {
      text.textContent = "已取消，可重新下载";
    } else if (dl.phase === "error") {
      text.textContent = dl.error || "下载失败";
    }
  }

  async function pollEngDownload() {
    const res = await api("/api/engines/download/status");
    if (res.ok) {
      store.engines = store.engines || {};
      store.engines.download = res.download;
      renderEngDownload();
      if (!res.download.running) {
        clearInterval(engPollTimer); engPollTimer = null;
        if (res.download.phase === "done") { toast(res.download.message || "已安装"); await loadEngines(); }
        else if (res.download.phase === "cancelled") { toast("已取消"); await loadEngines(); }
        else if (res.download.phase === "error") { toast(res.download.error || "下载失败", true); await loadEngines(); }
      }
    }
  }

  async function activateEngine(path) {
    let res = await api("/api/engines/activate", { path });
    if (!res.ok && /运行/.test(res.error || "")) {
      if (!confirm("引擎正在运行。停止引擎并切换版本？")) return;
      await api("/api/engine/stop", {});
      await new Promise((r) => setTimeout(r, 1200));
      res = await api("/api/engines/activate", { path });
    }
    toast(res.message || res.error, !res.ok);
    if (res.ok) { await poll(); await loadEngines(); }
  }

  function openRemoveDialog(path) {
    const row = ((store.engines || {}).engines || []).find((e) => e.path === path);
    if (!row) return;
    if (row.active) { toast("当前引擎不能移除，先切换到别的版本", true); return; }
    const modal = $("#eng-modal");
    modal.dataset.path = path;
    $("#eng-modal-title").textContent = `移除引擎 v${row.version}`;
    $("#eng-modal-text").textContent = row.path;
    const del = $("#eng-modal-del");
    del.checked = false;
    $("#eng-modal-del-label").textContent =
      `同时删除引擎文件${row.size_mb ? `（${row.size_mb} MB）` : ""}`;
    $("#eng-modal-warn").hidden = true;
    const ok = $("#eng-modal-ok");
    ok.textContent = "移除";
    ok.className = "btn primary";
    modal.hidden = false;
    del.focus();
  }

  function closeRemoveDialog() {
    const modal = $("#eng-modal");
    if (modal) modal.hidden = true;
  }

  async function confirmRemoveEngine() {
    const modal = $("#eng-modal");
    const path = modal.dataset.path || "";
    const deleteFiles = $("#eng-modal-del").checked;
    closeRemoveDialog();
    const res = await api("/api/engines/remove", { path, delete_files: deleteFiles });
    toast(res.message || res.error, !res.ok);
    if (res.ok) await loadEngines();
  }

  async function checkEngineUpdate(force) {
    const res = await api(`/api/engines/check?force=${force ? 1 : 0}`);
    if (res.ok) {
      store.engines = store.engines || {};
      store.engines.update = res.update;
      renderEngines();
      toast(res.update.error || (res.update.latest ? `最新版本 v${res.update.latest.version}` : "已检查"),
            Boolean(res.update.error));
    } else {
      toast(res.error || "检查失败", true);
    }
  }

  function bindEngines() {
    // 委托到 document：即使绑定时机早于元素解析也不会失效
    document.addEventListener("click", (ev) => {
      const t = ev.target;
      if (!(t instanceof Element)) return;
      if (t.closest("#eng-modal-cancel")) { ev.preventDefault(); closeRemoveDialog(); return; }
      if (t.closest("#eng-modal-ok")) { ev.preventDefault(); confirmRemoveEngine(); return; }
      if (t.id === "eng-modal") { closeRemoveDialog(); }
    });
    document.addEventListener("change", (ev) => {
      if (ev.target && ev.target.id === "eng-modal-del") {
        const del = $("#eng-modal-del");
        $("#eng-modal-warn").hidden = !del.checked;
        $("#eng-modal-ok").textContent = del.checked ? "删除文件并移除" : "移除";
      }
    });
    document.addEventListener("keydown", (ev) => {
      const modal = $("#eng-modal");
      if (ev.key === "Escape" && modal && !modal.hidden) closeRemoveDialog();
    });
    on("#eng-unhide", "click", async () => {
      const res = await api("/api/engines/unhide", {});
      toast(res.message || res.error, !res.ok);
      if (res.ok) await loadEngines();
    });
    on("#eng-check", "click", () => checkEngineUpdate(true));
    on("#eng-rescan", "click", async () => { await loadEngines(); toast("已重新检测"); });
    on("#eng-open-cur", "click", async () => {
      const active = (store.engines || {}).active || {};
      if (!active.path) { toast("还没有选择引擎", true); return; }
      await api("/api/engines/reveal", { path: active.path });
    });
    on("#eng-release", "click", () => {
      const url = $("#eng-release").dataset.url;
      if (url) window.open(url, "_blank");
    });
    on("#eng-cancel", "click", async () => {
      const btn = $("#eng-cancel");
      if (btn) { btn.disabled = true; }
      const text = $("#eng-dl-text");
      if (text) text.textContent = "正在取消…";
      const res = await api("/api/engines/download/cancel", {});
      toast(res.message || res.error, !res.ok);
    });
    on("#eng-download", "click", async () => {
      const version = $("#eng-download").dataset.version || "";
      const res = await api("/api/engines/download", { version });
      toast(res.message || res.error, !res.ok);
      if (res.ok) {
        if (engPollTimer) clearInterval(engPollTimer);
        engPollTimer = setInterval(pollEngDownload, 900);
        await pollEngDownload();
      }
    });
    // 更新卡片里的选项改动即保存
    const saveEngSettings = async () => {
      const settings = {
        engine_mirror: $("#eng-mirror").value,
        engine_auto_check: $("#eng-auto").value === "1",
        engine_include_prerelease: $("#eng-pre").value === "1",
      };
      const res = await api("/api/settings", { settings });
      if (!res.ok) { toast(res.error || "保存失败", true); return; }
      store.settings = res.settings;
      toast("已保存");
    };
    ["#eng-mirror", "#eng-auto", "#eng-pre"].forEach((sel) => {
      on(sel, "change", saveEngSettings);
    });
    on("#eng-import", "click", async () => {
      const picked = await api("/api/models/pick", { mode: "zip" });
      if (!picked.ok || !picked.path) return;
      const res = await api("/api/engines/import", { zip: picked.path });
      toast(res.message || res.error, !res.ok);
      if (res.ok) await loadEngines();
    });
  }

  function bind() {
    // 概览
    on("#ov-start", "click", async () => { await startEngine(); go("run"); });
    on("#ov-stop", "click", stopEngine);
    on("#ov-restart", "click", restartEngine);
    // 热门模型（来源在设置里选）
    on("#hot-refresh", "click", () => { loadHot(true); toast("正在刷新榜单…"); });
    on("#hot-source-btn", "click", () => { go("settings"); });
    on("#st-engine-root", "change", async () => {
      const value = $("#st-engine-root").value.trim();
      const res = await api("/api/settings", { settings: { engine_root: value } });
      toast(res.ok ? "已保存引擎仓库" : (res.error || "保存失败"), !res.ok);
      if (res.ok) {
        store.settings = res.settings;
        const hint = $("#st-eng-root-hint");
        if (hint) hint.textContent = value || t("默认：工作区\\engines");
      }
    });
    on("#st-engine-root-reset", "click", async () => {
      $("#st-engine-root").value = "";
      const res = await api("/api/settings", { settings: { engine_root: "" } });
      toast(res.ok ? "已恢复默认引擎仓库" : (res.error || "保存失败"), !res.ok);
      if (res.ok) {
        store.settings = res.settings;
        const hint = $("#st-eng-root-hint");
        if (hint) hint.textContent = t("默认：工作区\\engines");
      }
    });

    async function saveSource() {
      const settings = {
        model_source: $("#st-model-source").value,
        modelscope_token: $("#st-ms-token").value.trim(),
      };
      const res = await api("/api/settings", { settings });
      if (!res.ok) { toast(res.error || "保存失败", true); return; }
      store.settings = res.settings;
      toast("来源已保存");
      await poll();
      fillSettings();
      await loadHot(true);
    }
    on("#st-src-test", "click", async () => { await loadHot(true); toast("已拉取一次榜单"); });

    // 登录账号
    // 密码框被浏览器自动填充时不要误提交：只有人手输入过才算数
    ["#st-auth-pass", "#st-auth-pass2"].forEach((sel) => {
      const el = $(sel);
      if (el) {
        ["input", "keydown", "paste"].forEach((ev) =>
          el.addEventListener(ev, () => { el.dataset.touched = "1"; }));
      }
    });

    async function saveAuth() {
      const user = ($("#st-auth-user").value || "").trim();
      const passEl = $("#st-auth-pass");
      const pass2El = $("#st-auth-pass2");
      const pass = passEl.value || "";
      const pass2 = pass2El.value || "";
      const touched = passEl.dataset.touched === "1" || pass2El.dataset.touched === "1";
      if (!user) { toast("用户名不能为空", true); return; }

      if (pass || pass2) {
        if (!touched) {
          toast("密码框是浏览器自动填的，请手动输入一次", true);
          passEl.value = ""; pass2El.value = "";
          return;
        }
        if (pass !== pass2) { toast("两次输入的密码不一样", true); return; }
        if (pass.length < 8) { toast("密码至少 8 位", true); return; }
        if (!window.confirm("确定修改登录密码？改完之后所有已登录的设备都会掉线。")) return;
      }

      const payload = {
        settings: {
          auth_user: user,
          login_max_fails: Number($("#st-auth-fails").value) || 5,
          login_lock_minutes: Number($("#st-auth-lock").value) || 30,
        },
      };
      if (pass) { payload.password = pass; payload.password_confirm = pass2; }

      const res = await api("/api/settings", payload);
      if (!res.ok) { toast(res.error || "保存失败", true); return; }
      store.settings = res.settings;
      passEl.value = ""; pass2El.value = "";
      delete passEl.dataset.touched;
      delete pass2El.dataset.touched;
      fillSettings();
      toast(pass ? "账号已更新（其它已登录的设备会失效）" : "用户名已保存");
    }
    on("#st-auth-logout", "click", async () => {
      await api("/api/logout", {});
      location.reload();
    });
    on("#st-auth-unlock", "click", async () => {
      const res = await api("/api/auth/unlock", {});
      toast(res.message || res.error || "已处理", !res.ok);
    });

    const localeSelect = $("#st-locale");
    if (localeSelect) {
      localeSelect.addEventListener("change", async () => {
        const value = localeSelect.value;
        if (window.I18N) await window.I18N.setLocale(window.I18N.resolve(value));
        const res = await api("/api/settings", { settings: { locale: value } });
        if (res && res.ok) store.settings = res.settings;
        syncQuickControls();
        toast("界面语言已切换");
      });
    }

    // 侧栏快捷配置：语言 / 配色
    const qTheme = $("#q-theme");
    if (qTheme) {
      qTheme.addEventListener("change", async () => {
        const mode = qTheme.value;
        const res = await api("/api/settings", { settings: { theme: mode } });
        if (!res.ok) { toast(res.error || "保存失败", true); syncQuickControls(); return; }
        store.settings = res.settings;
        applyTheme();
        renderThemePicker();
      });
    }
    const qLocale = $("#q-locale");
    if (qLocale) {
      qLocale.addEventListener("change", async () => {
        const value = qLocale.value;
        if (window.I18N) await window.I18N.setLocale(window.I18N.resolve(value));
        const res = await api("/api/settings", { settings: { locale: value } });
        if (res && res.ok) store.settings = res.settings;
        syncQuickControls();
        toast("界面语言已切换");
      });
    }

    // 外观：白天 / 夜间 / 跟随系统
    $$("[data-theme-opt]").forEach((btn) => {
      btn.addEventListener("click", () => setTheme(btn.dataset.themeOpt));
    });
    if (window.matchMedia) {
      THEME_MQ.addEventListener("change", () => { if (themeMode() === "auto") applyTheme(); });
    }

    // 上下文下拉：切换时更新 KV 估算
    on("#run-ctx", "change", () => {
      $("#run-ctx-note").textContent = ctxNote($("#run-ctx").value);
    });

    // 模型
    on("#md-import", "click", importModel);
    bindEngines();
    on("#md-refresh", "click", loadModels);
    on("#md-path-add", "click", async () => {
      const path = $("#md-path").value.trim();
      if (!path) return;
      const res = await api("/api/models/import", { path });
      toast(res.message || res.error, !res.ok);
      if (res.ok) { $("#md-path").value = ""; await loadModels(); await poll(); }
    });

    // 运行
    on("#run-start", "click", startEngine);
    on("#run-stop", "click", stopEngine);
    on("#run-restart", "click", restartEngine);

    // 对话（性能自测）
    on("#chat-send", "click", sendChat);
    on("#chat-clear", "click", () => {
      store.chat = { messages: [], decode: [], last: null, busy: false };
      persistChat();
      renderChatPage();
      toast("对话已清空");
    });
    on("#chat-text", "keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) {
        ev.preventDefault();
        sendChat();
      }
    });
    ["#chat-temp", "#chat-maxtok", "#chat-effort"].forEach((sel) => {
      $(sel).addEventListener("change", saveChatOpts);
    });
    on("#run-log-clear", "click", () => { store.logLines = []; $("#run-log").textContent = ""; });
    document.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-copy]");
      if (!btn) return;
      const target = $("#" + btn.dataset.copy);
      const text = target ? String(target.textContent || "").trim() : "";
      copyText(text, "已复制", target);
    });


    // 路径扫描
    on("#st-scan", "click", scanPaths);

    // 分层规划
    // 启动参数：改动即自动保存，并顺带刷新占用预估
    ["#run-port", "#run-ctx", "#run-kv", "#run-running", "#run-vision", "#run-ple",
     "#run-spec", "#run-vram", "#run-ram", "#run-cache", "#run-extra",
     "#run-peer-reserve", "#run-resident"]
      .forEach((sel) => {
        on(sel, "input", schedulePlan);
        on(sel, "change", schedulePlan);
      });
    on("#run-gpu-mode", "change", () => { syncGpuMode(); schedulePlan(); });
    on("#run-gpus", "change", (ev) => {
      if (ev.target && ev.target.matches('input[type="checkbox"]') && !selectedGpuIds().length) {
        ev.target.checked = true;
        toast("至少保留一张显卡", true);
      }
      syncGpuMode();
      schedulePlan();
    });
    on("#plan-refresh", "click", loadRunPlan);
    on("#run-lan", "change", schedulePlan);
    on("#top-engine", "click", () => go("engines"));
    on("#run-model", "change", () => {
      persistCurrentModel($("#run-model").value);
      schedulePlan();
    });

    // 检测（现在是设置里的自检卡片）
    on("#dt-run", "click", loadDetect);
    on("#dt-test", "click", testRequest);

    // 设置
    // 设置项改动即保存（500ms 防抖），成功给提示
    ["#st-engine", "#st-watchdog", "#st-autostart", "#st-autostart-hidden",
     "#st-close-action", "#st-auto-model"].forEach((sel) => on(sel, "change", scheduleSettingsSave));
    on("#st-window-mode", "change", scheduleSettingsSave);
    on("#st-model-source", "change", saveSource);
    on("#st-ms-token", "change", saveSource);
    on("#st-auth-user", "change", saveAuth);
    on("#st-auth-fails", "change", saveAuth);
    on("#st-auth-lock", "change", saveAuth);
    on("#st-auth-pass2", "change", () => {
      if (($("#st-auth-pass").value || "") || ($("#st-auth-pass2").value || "")) saveAuth();
    });
    on("#st-web-token", "change", applyWeb);
    on("#run-key", "change", saveApiKey);

    on("#st-autostart", "change", () => {
      $("#st-autostart-hidden").disabled = !$("#st-autostart").checked;
    });
    on("#st-copy-autostart", "click", async () => {
      const info = (await api("/api/state")).autostart || {};
      if (!info.enabled || !info.command) { toast("还没有登记开机自启", true); return; }
      copyText(info.command, "已复制自启命令");
    });

    // 局域网 Web 访问
    async function applyWeb() {
      const enabled = $("#st-web-lan").checked;
      const token = $("#st-web-token").value.trim();
      const res = await api("/api/web", { enabled, token });
      if (res.ok) {
        store.settings = res.settings;
        toast(res.message || "已应用");
        fillSettings();
        await poll();
      } else {
        toast(res.error || res.message || "应用失败", true);
        await poll();
      }
    }
    on("#st-web-gen", "click", async () => {
      const bytes = new Uint8Array(4);
      crypto.getRandomValues(bytes);
      $("#st-web-token").value = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
      toast("已生成新访问码，正在应用");
      await applyWeb();
    });
    on("#st-web-copy", "click", () => {
      const web = store.web || {};
      const url = (web.urls || [])[0];
      if (!url) { toast("先开启局域网访问再复制", true); return; }
      copyText(url, "已复制，其他电脑直接在浏览器打开");
    });
    on("#st-web-lan", "change", async () => {
      const tokenInput = $("#st-web-token");
      if ($("#st-web-lan").checked && !tokenInput.value.trim()) {
        const bytes = new Uint8Array(4);
        crypto.getRandomValues(bytes);
        tokenInput.value = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
      }
      await applyWeb();
    });
    on("#run-recommend", "click", async () => {
      const model = $("#run-model").value || (store.settings || {}).last_model || "";
      if (!model) { toast("先选一个模型", true); return; }
      const gpuIds = selectedGpuIds();
      const res = await api("/api/recommend?model=" + encodeURIComponent(model)
        + "&gpu=" + encodeURIComponent(gpuIds.join(",") || "0"));
      if (!res.ok || !res.preset) { toast("这个模型还没有推荐参数", true); return; }
      const rec = res.preset.settings;
      $("#run-kv").value = rec.kv;
      $("#run-kvres").value = rec.kv_resident ?? 0;
      $("#run-ple").value = rec.ple_io;
      $("#run-running").value = rec.max_running;
      if ($("#run-vision")) $("#run-vision").value = rec.vision || "dynamic";
      if (rec.max_context) $("#run-ctx").value = String(rec.max_context);
      $("#run-vram").value = rec.vram_reserve_mib;
      $("#run-ram").value = rec.ram_reserve_mib;
      $("#run-spec").value = rec.spec;
      $("#run-cache").value = rec.expert_cache || "auto";
      if (rec.gpu) setGpuPicker(rec.gpu);
      $("#run-gpu-mode").value = rec.gpu_mode || "";
      $("#run-peer-reserve").value = rec.peer_reserve_mib ?? 0;
      $("#run-resident").value = rec.resident_budget_gib ?? 0;
      syncGpuMode();
      const note = $("#run-rec-note");
      if (note) { note.hidden = false; note.textContent = res.preset.label + "：" + res.preset.note; }
      if (engineBusy()) {
        toast("参数已填入；停止引擎后点「保存并启动」生效");
        return;
      }
      await saveRunNow();
      toast("已应用推荐参数");
    });

    on("#run-key-gen", "click", async () => {
      const res = await api("/api/settings/key", {});
      if (res.ok) {
        store.settings = res.settings;
        $("#run-key").value = res.settings.api_key;
        toast("已生成新的 API Key，重启引擎后生效");
      }
    });
    on("#run-key-copy", "click", () => {
      const key = $("#run-key").value.trim();
      if (!key) { toast("还没有 API Key，点「生成」", true); return; }
      copyText(key, "已复制 API Key", $("#run-key"));
    });
    async function saveApiKey() {
      const res = await api("/api/settings", { settings: { api_key: $("#run-key").value.trim() } });
      if (!res.ok) { toast(res.error || "保存失败", true); return; }
      store.settings = res.settings;
      toast("API Key 已保存，重启引擎后生效");
    }
    on("#st-dir-add", "click", async () => {
      const picked = await api("/api/models/pick", { mode: "dir" });
      if (picked.ok && picked.path) {
        store.settings.models_dirs = store.settings.models_dirs || [];
        if (!store.settings.models_dirs.includes(picked.path)) store.settings.models_dirs.push(picked.path);
        renderDirs();
      }
    });
    on("#st-open-data", "click", async () => {
      const info = await api("/api/data-dir");
      if (info.ok && info.path) await api("/api/models/reveal", { path: info.path });
    });
    $$("[data-pick]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const picked = await api("/api/models/pick", { mode: btn.dataset.pick });
        if (!picked.ok || !picked.path) return;
        const target = $("#" + btn.dataset.target);
        if (!target) return;
        target.value = picked.path;
        // 浏览选完要触发 change，设置项现在是改动即保存
        target.dispatchEvent(new Event("change", { bubbles: true }));
      });
    });

    // 心跳
    setInterval(() => {
      if (document.hidden) return;
      fetch("api/heartbeat", { method: "POST" }).catch(() => {});
    }, 4000);
  }

  /* ---------------- 启动 ---------------- */
  async function boot() {
    bind();
    restoreChat();
    restoreChatOpts();
    try {
      const net = await api("/api/net");
      if (net.ok) store.ips = net.ips || [];
    } catch { /* 忽略 */ }
    await poll();          // 先把状态拿回来，再渲染页面，避免用空表单覆盖配置
    await loadModels();
    await refreshHw();     // 运行页的显卡勾选项需要先拿到硬件列表
    go((location.hash || "#overview").slice(1));
    loadHot(false);
    setInterval(() => { if (!document.hidden) refreshHw(); }, 3000);
    setInterval(() => { if (!document.hidden) poll(); }, 1500);
    setInterval(() => { if (!document.hidden) pollLogs(); }, 1000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
    window.addEventListener("resize", () => { if (store.page === "monitor") renderExpertMap(); });
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
