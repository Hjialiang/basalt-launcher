"""同一提示词、不同温度：看输出差异与投机解码命中率的变化。"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8799"
PROMPT = "用 60 字介绍杭州西湖，并给出一个适合秋天去的理由。"


def chat(temperature, max_tokens=400):
    payload = {"messages": [{"role": "user", "content": PROMPT}],
               "max_tokens": max_tokens, "temperature": temperature, "effort": "off"}
    req = urllib.request.Request(
        BASE + "/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        return json.load(resp)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    for temp in (0.0, 0.5, 1.0, 1.5):
        d = chat(temp)
        t = d.get("timings") or {}
        u = d.get("usage") or {}
        acc = (100.0 * t.get("drafts_ok", 0) / t["drafts"]) if t.get("drafts") else 0
        print("温度 %.1f  解码 %5.1f tok/s  草稿命中 %2.0f%% (%d/%d)  输出 %d tokens" % (
            temp, t.get("decode_tps", 0), acc, t.get("drafts_ok", 0), t.get("drafts", 0),
            u.get("completion_tokens", 0)))
        print("        开头：%s" % (d.get("text") or "").strip().replace("\n", " ")[:60])
        print()


if __name__ == "__main__":
    raise SystemExit(main())
