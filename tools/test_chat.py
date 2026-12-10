"""多轮长对话自测：验证上下文增长时每轮都能完成。"""
import json
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8799"
MAX_CTX = 131072


def chat(messages, max_tokens=768):
    payload = {"messages": messages, "max_tokens": max_tokens, "temperature": 0.6, "effort": "off"}
    req = urllib.request.Request(
        BASE + "/api/chat", data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.load(resp), time.time() - t0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    messages = []
    for i in range(1, 9):
        ask = ("第 %d 轮：用 120 字左右讲一个分布式系统的知识点，主题不要和前面重复；"
               "结尾单独一行写：ROUND-%d-OK。" % (i, i))
        messages.append({"role": "user", "content": ask})
        data, seconds = chat(messages)
        if not data.get("ok"):
            print("第 %d 轮失败：%s" % (i, data.get("error")))
            return 1
        messages.append({"role": "assistant", "content": data["text"]})
        usage = data["usage"]
        print("第 %d 轮: finish=%s%s in=%d out=%d 上下文=%d/%d %.1fs" % (
            i, data["finish"], " (截断)" if data.get("truncated") else "",
            usage["prompt_tokens"], usage["completion_tokens"], usage["total_tokens"], MAX_CTX, seconds))
    print("全部完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
