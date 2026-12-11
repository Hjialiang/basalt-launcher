/* 界面多语言：简体中文（源语言）/ 繁體中文 / English / 日本語
 *
 * 做法：中文是源文案，其它语言是一张「中文原文 → 译文」的字典。
 * 页面渲染出来的文本节点、placeholder / title / aria-label 都会被就地替换；
 * 之后 Dynamo 更新（轮询、弹窗、toast）由 MutationObserver 继续翻译。
 * 这样不用给几百处调用点加 t()，后端返回的中文提示也能命中字典。
 */
(() => {
  const LOCALES = ["zh-CN", "zh-TW", "en", "ja"];
  const NAMES = { "zh-CN": "简体中文", "zh-TW": "繁體中文", en: "English", ja: "日本語" };
  const STORAGE = "basalt.locale";
  const ATTRS = ["placeholder", "title", "aria-label"];

  let locale = "zh-CN";
  let dict = null;                 // { 中文原文: 译文 }
  let titleSource = "";            // <title> 的中文原文
  let observer = null;
  let applying = false;

  /* 带数字的片段用正则兜住（精确匹配打不到这些）*/
  const PATTERNS = {
    "zh-TW": [
      [/(\d+)\s*時\s*(\d+)\s*分/g, "$1 時 $2 分"],
      [/(\d+)\s*分\s*(\d+)\s*秒/g, "$1 分 $2 秒"],
    ],
    en: [
      [/(\d+)\s*时\s*(\d+)\s*分/g, "$1h $2m"],
      [/(\d+)\s*分\s*(\d+)\s*秒/g, "$1m $2s"],
      [/(\d+)\s*分钟/g, "$1 min"],
      [/(\d+)\s*秒/g, "$1 s"],
      [/占用\s*(\d+)%/g, "usage $1%"],
    ],
    ja: [
      [/(\d+)\s*时\s*(\d+)\s*分/g, "$1 時間 $2 分"],
      [/(\d+)\s*分\s*(\d+)\s*秒/g, "$1 分 $2 秒"],
      [/占用\s*(\d+)%/g, "使用率 $1%"],
    ],
  };

  /* 短标签（端口/上下文/已加载…）在长句里也要翻，用于运行时拼出来的文案 */
  let fragments = null;

  const sourceText = new WeakMap();   // 文本节点 -> 原始中文
  const lastWritten = new WeakMap();  // 文本节点 -> 我们上次写进去的译文
  const sourceAttr = new WeakMap();   // 元素 -> {attr: 原始值}

  function normalize(tag) {
    const t = String(tag || "").toLowerCase();
    if (t.startsWith("zh")) {
      return /hant|tw|hk|mo/.test(t) ? "zh-TW" : "zh-CN";
    }
    if (t.startsWith("ja")) return "ja";
    if (t.startsWith("en")) return "en";
    return "zh-CN";
  }

  function systemLocale() {
    return normalize((navigator.languages && navigator.languages[0]) || navigator.language || "zh-CN");
  }

  function savedLocale() {
    try { return localStorage.getItem(STORAGE) || ""; } catch (e) { return ""; }
  }

  function resolve(setting) {
    if (LOCALES.includes(setting)) return setting;
    const saved = savedLocale();
    if (LOCALES.includes(saved)) return saved;
    return systemLocale();
  }

  async function load(code) {
    if (code === "zh-CN") return null;
    const resp = await fetch(`i18n/${code}.json`, { cache: "no-store" });
    if (!resp.ok) throw new Error("i18n " + resp.status);
    return resp.json();
  }

  function buildFragments() {
    fragments = [];
    if (!dict) return;
    for (const [key, value] of Object.entries(dict)) {
      if (key.length > 14) continue;
      if (/[$%{}<>|]/.test(key)) continue;        // 跳过模板/代码片段
      if (key === value) continue;
      if (/[\u4e00-\u9fff]/.test(key) === false) continue;
      fragments.push([key, value]);
    }
    fragments.sort((a, b) => b[0].length - a[0].length);
  }

  function applyPatterns(text) {
    const rules = PATTERNS[locale] || [];
    let out = text;
    for (const [re, rep] of rules) out = out.replace(re, rep);
    return out;
  }

  let templates = null;

  function buildTemplates() {
    templates = [];
    if (!dict) return;
    for (const [key, value] of Object.entries(dict)) {
      const hasDollar = key.includes("${");
      const hasBrace = /\{[A-Za-z_][\w.]*\}/.test(key);
      if (!hasDollar && !hasBrace) continue;
      if (key.includes("<") || key.includes(">")) continue;
      if (!/[\u4e00-\u9fff]/.test(key)) continue;
      if (/[\u4e00-\u9fff]/.test(value)) continue;    // 译文里还有中文就没必要套
      const parts = key.split(/\$\{[^}]*\}|\{[A-Za-z_][\w.]*\}/);
      const literal = parts.join("");
      if (literal.trim().length < 4) continue;        // 固定文字太少容易误伤
      const pattern = parts
        .map((piece) => piece.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
        .join("(.+?)");
      try {
        templates.push([new RegExp(pattern, "g"), value]);
      } catch (e) { /* 跳过非法模板 */ }
    }
  }

  function applyTemplates(text) {
    if (!templates) return text;
    let out = text;
    for (const [re, value] of templates) {
      out = out.replace(re, (...args) => {
        const groups = args.slice(0, -2);             // match / groups… / offset / string
        let i = 0;
        const filled = value.replace(/\$\{[^}]*\}|\{[A-Za-z_][\w.]*\}/g, () =>
          (groups[++i] !== undefined ? groups[i] : ""));
        return filled || args[0];
      });
      if (!/[\u4e00-\u9fff]/.test(out)) break;
    }
    return out;
  }

  function applyFragments(text) {
    if (!fragments) return text;
    let out = text;
    for (const [key, value] of fragments) {
      if (out.includes(key)) out = out.split(key).join(value);
    }
    return out;
  }

  function translate(text) {
    if (!dict) return text;
    const key = text.trim();
    if (!key) return text;
    const hit = dict[key];
    if (hit) {
      const lead = text.match(/^\s*/)[0];
      const tail = text.match(/\s*$/)[0];
      return lead + hit + tail;
    }
    if (!/[\u4e00-\u9fff]/.test(text)) return text;
    const viaTemplate = applyTemplates(text);
    return applyFragments(applyPatterns(viaTemplate));
  }

  function translateNode(node) {
    const current = node.nodeValue;
    if (!current || !current.trim()) return;
    const remembered = sourceText.get(node);
    const wrote = lastWritten.get(node);
    // 没有记录 → 当前值就是原文；
    // 有记录但当前值不是我们写的 → 说明 JS 改了内容，把当前值当新原文；
    // 否则用记下来的原文（切回中文时靠它还原）。
    let source;
    if (remembered === undefined) source = current;
    else if (wrote !== undefined && current !== wrote) source = current;
    else source = remembered;
    sourceText.set(node, source);
    const next = translate(source);
    if (next !== current) {
      node.nodeValue = next;
      lastWritten.set(node, next);
    } else {
      lastWritten.set(node, current);
    }
  }

  function translateAttrs(el) {
    if (!el || el.nodeType !== 1 || !ATTRS) return;
    let store = sourceAttr.get(el);
    if (!store) {
      store = {};
      sourceAttr.set(el, store);
    }
    for (const attr of ATTRS) {
      if (!el.hasAttribute(attr)) continue;
      const raw = attr in store ? store[attr] : el.getAttribute(attr);
      if (!raw || !raw.trim()) continue;
      store[attr] = raw;
      const next = translate(raw);
      if (next !== el.getAttribute(attr)) el.setAttribute(attr, next);
    }
  }

  function walk(root) {
    if (!root) return;
    if (root.nodeType === 3) {
      translateNode(root);
      return;
    }
    if (root.nodeType !== 1) return;
    translateAttrs(root);
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        const tag = n.parentNode && n.parentNode.nodeName;
        if (tag === "SCRIPT" || tag === "STYLE") return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    let node = walker.nextNode();
    while (node) {
      translateNode(node);
      node = walker.nextNode();
    }
    root.querySelectorAll("*").forEach(translateAttrs);
  }

  function applyAll() {
    if (applying) return;
    applying = true;
    try {
      walk(document.body);
      if (document.title) {
        if (!titleSource) titleSource = document.title;
        document.title = translate(titleSource);
      }
    } finally {
      applying = false;
    }
  }

  function startObserver() {
    if (observer) observer.disconnect();
    observer = new MutationObserver((records) => {
      if (applying) return;
      applying = true;
      try {
        for (const rec of records) {
          if (rec.type === "characterData") translateNode(rec.target);
          else if (rec.type === "attributes") translateAttrs(rec.target);
          else rec.addedNodes.forEach((n) => walk(n));
        }
      } finally {
        applying = false;
      }
    });
    observer.observe(document.body, {
      subtree: true, childList: true, characterData: true, attributes: true,
      attributeFilter: ATTRS,
    });
  }

  async function setLocale(code, { persist = true } = {}) {
    const next = LOCALES.includes(code) ? code : resolve(code);
    try {
      dict = await load(next);
    } catch (e) {
      dict = null;
      document.documentElement.dataset.i18nError = String(e && e.message || e);
    }
    buildFragments();
    buildTemplates();
    locale = next;
    document.documentElement.lang = next;
    document.documentElement.dataset.locale = next;
    if (persist) {
      try { localStorage.setItem(STORAGE, next); } catch (e) { /* 忽略 */ }
    }
    applyAll();
    document.dispatchEvent(new CustomEvent("i18n:change", { detail: { locale: next } }));
  }

  function t(text) {
    return dict ? translate(text) : text;
  }

  /* 登录页没有本地记录（换浏览器/换设备）时，问服务端要启动器里选的语言 */
  async function serverLocale() {
    try {
      const resp = await fetch("api/session", { cache: "no-store" });
      if (!resp.ok) return "";
      const data = await resp.json();
      return (data && data.locale) || "";
    } catch (e) {
      return "";
    }
  }

  document.addEventListener("DOMContentLoaded", async () => {
    const saved = savedLocale();
    let initial = resolve(saved);
    if (!LOCALES.includes(saved)) {
      const fromServer = await serverLocale();
      if (fromServer) initial = resolve(fromServer);
    }
    await setLocale(initial, { persist: false });
    startObserver();
    applyAll();
    delete document.documentElement.dataset.i18nPending;
  });

  window.I18N = {
    LOCALES, NAMES, resolve, systemLocale, savedLocale,
    get locale() { return locale; },
    setLocale, t, apply: applyAll, normalize,
  };
})();
