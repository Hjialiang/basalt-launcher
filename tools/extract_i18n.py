"""抽取需要翻译的中文字符串（前端 + 后端面向用户的文案），供翻译使用。"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CJK = re.compile(r"[\u4e00-\u9fff]")
strings: dict[str, str] = {}


def add(text: str, where: str) -> None:
    text = text.strip()
    if not text or not CJK.search(text):
        return
    if len(text) > 220:
        return
    strings.setdefault(text, where)


# ---------- 前端 ----------
for name in ("index.html", "login.html"):
    body = (ROOT / "web" / name).read_text(encoding="utf-8")
    body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S)
    for m in re.findall(r">([^<>{}]*[\u4e00-\u9fff][^<>{}]*)<", body):
        add(m, name)
    for m in re.findall(r'(?:placeholder|title|aria-label)="([^"]*[\u4e00-\u9fff][^"]*)"', body):
        add(m, name)

for name in ("app.js", "login.js"):
    text = (ROOT / "web" / name).read_text(encoding="utf-8")
    for m in re.findall(r'"([^"\n]*[\u4e00-\u9fff][^"\n]*)"', text):
        add(m, name)
    for m in re.findall(r"'([^'\n]*[\u4e00-\u9fff][^'\n]*)'", text):
        add(m, name)
    for m in re.findall(r"`([^`]*[\u4e00-\u9fff][^`]*)`", text):
        add(m, name)

# ---------- 后端（会出现在界面/提示里的文案） ----------
for name in ("api.py", "engine.py", "probe.py", "planner.py", "models.py", "net.py",
             "pyenv.py", "hub.py", "main.py", "settings.py", "auth.py", "telemetry.py"):
    text = (ROOT / "launcher" / name).read_text(encoding="utf-8")
    for m in re.findall(r'"([^"\n]*[\u4e00-\u9fff][^"\n]*)"', text):
        if "%s" in m or "{" in m or "}" in m:
            continue          # 模板串单独处理，先跳过
        add(m, f"launcher/{name}")
    for m in re.findall(r"'([^'\n]*[\u4e00-\u9fff][^'\n]*)'", text):
        add(m, f"launcher/{name}")

out = ROOT / "tools" / "i18n-source.json"
out.write_text(json.dumps(strings, ensure_ascii=False, indent=1), encoding="utf-8")
print("字符串数:", len(strings), "->", out)
by_where: dict[str, int] = {}
for w in strings.values():
    by_where[w] = by_where.get(w, 0) + 1
print("来源分布:", by_where)
