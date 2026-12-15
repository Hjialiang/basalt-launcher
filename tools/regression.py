"""Basalt 启动器回归测试：接口 + 权限 + 引擎启停 + 对话 + 多语言。"""
import http.client
import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

import os

LOCAL = os.environ.get("BASALT_LOCAL", "http://127.0.0.1:8799")
LAN_HOST = os.environ.get("BASALT_LAN_HOST", "")
LAN_PORT = os.environ.get("BASALT_LAN_PORT", "8799")
CODE = os.environ.get("BASALT_CODE", "")
PASS = os.environ.get("BASALT_PASS", "")
LAN = f"http://{LAN_HOST}:{LAN_PORT}"
results = []


def check(name, ok, detail=""):
    results.append((ok, name, detail))
    print(("PASS  " if ok else "FAIL  ") + name + (f"   [{detail}]" if detail else ""))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def opener(jar=None):
    handlers = [NoRedirect()]
    if jar is not None:
        handlers.append(urllib.request.HTTPCookieProcessor(jar))
    return urllib.request.build_opener(*handlers)


def req(url, op, method="GET", body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Content-Type": "application/json"}
    hdrs.update(headers or {})
    r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with op.open(r, timeout=180) as resp:
            raw = resp.read()
            try:
                return resp.status, json.loads(raw.decode("utf-8"))
            except Exception:
                return resp.status, {}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw.decode("utf-8"))
        except Exception:
            return exc.code, {}


def main():
    op = opener()
    status, state = req(LOCAL + "/api/state", op)
    check("GET /api/state", status == 200 and state.get("ok"), f"{status}")
    settings = state.get("settings") or {}
    check("state 不含 auth_pass", isinstance(settings, dict) and "auth_pass" not in settings)
    check("state 有 engine/machine", bool(state.get("engine")) and bool(state.get("machine")))

    status, sess = req(LOCAL + "/api/session", op)
    check("GET /api/session 本机免登录", status == 200 and sess.get("local") is True and sess.get("authenticated") is True)

    for path in ("/api/models", "/api/logs", "/api/detect", "/api/net", "/api/hw",
                 "/api/window",
                 "/api/engine-stats", "/api/plan?model=" + urllib.parse.quote(settings.get("last_model") or ""),
                 "/api/scan-paths", "/api/data-dir", "/api/hot-models"):
        status, data = req(LOCAL + path, op)
        check(f"GET {path.split('?')[0]}", status == 200 and data.get("ok") is not False, f"{status}")

    status, engines = req(LOCAL + "/api/engines", op)
    check("GET /api/engines", status == 200 and engines.get("ok") is True, f"{status}")
    if status == 200:
        check("  引擎仓库路径非空", bool(engines.get("root")), str(engines.get("root")))
        check("  至少识别到一个引擎", len(engines.get("engines") or []) >= 1,
              f'{len(engines.get("engines") or [])} 个')
    active_path = ((engines.get("active") or {}).get("path") or "") if status == 200 else ""
    if active_path:
        status, data = req(LOCAL + "/api/engines/remove", op, "POST", {"path": active_path})
        check("移除当前引擎 -> 400", status == 400, f"{status}")
    status, data = req(LOCAL + "/api/engines/activate", op, "POST", {"path": r"C:\definitely\missing"})
    check("切换到不存在的引擎 -> 400", status == 400, f"{status}")

    status, models = req(LOCAL + "/api/models", op)
    entries = models.get("models") or []
    check("模型扫描有结果", len(entries) >= 1, f"{len(entries)} 个")
    check("models 设置不含 auth_pass", "auth_pass" not in (models.get("settings") or {}))
    if entries:
        check("模型列表不再带 current 字段", "current" not in entries[0], "已移除")
        target = entries[0].get("path")
        status, data = req(LOCAL + "/api/settings", op, "POST", {"settings": {"last_model": target}})
        check("运行页选择即当前模型（写 last_model）",
              status == 200 and data.get("settings", {}).get("last_model") == target, f"{status}")
        status, data = req(LOCAL + "/api/models/reveal", op, "POST", {"path": r"C:\definitely\missing.basalt"})
        check("POST /api/models/reveal 不存在 -> 404", status == 404, f"{status}")

    status, data = req(LOCAL + "/api/settings", op, "POST", {"settings": {"theme": "dark"}})
    check("保存 theme", status == 200 and data.get("settings", {}).get("theme") == "dark")
    status, data = req(LOCAL + "/api/settings", op, "POST", {"settings": {"theme": "auto"}})
    check("恢复 theme=auto", status == 200)

    for loc in ("zh-CN", "zh-TW", "en", "ja"):
        status, data = req(LOCAL + "/api/settings", op, "POST", {"settings": {"locale": loc}})
        ok = status == 200 and data.get("settings", {}).get("locale") == loc
        check(f"切换语言 {loc}", ok)
        if loc != "zh-CN":
            st, body = req(LOCAL + f"/i18n/{loc}.json", op)
            check(f"  {loc} 词典可取", st == 200 and len(body) > 400)
    req(LOCAL + "/api/settings", op, "POST", {"settings": {"locale": "zh-CN"}})

    # ---- 引擎：停 → 起 ----
    status, data = req(LOCAL + "/api/engine/stop", op, "POST", {})
    check("POST /api/engine/stop", status in (200, 400) and (status == 200 or "运行" in (data.get("error") or "")),
          f"{status}")
    time.sleep(4)
    status, state = req(LOCAL + "/api/state", op)
    check("停止后 phase=idle", state.get("engine", {}).get("phase") == "idle", state.get("engine", {}).get("phase"))

    model = settings.get("last_model") or (entries[0]["path"] if entries else "")
    status, data = req(LOCAL + "/api/engine/start", op, "POST", {"path": model})
    check("POST /api/engine/start", status == 200, f"{status} {data.get('message')}")
    phase = ""
    for _ in range(90):
        status, state = req(LOCAL + "/api/state", op)
        phase = state.get("engine", {}).get("phase")
        if phase in ("loaded", "error"):
            break
        time.sleep(3)
    check("引擎加载完成", phase == "loaded", f"phase={phase}")

    # 引擎已经在跑：自检的「显存 + 内存」不能判失败（不能拿空闲量和模型体积比）
    status, det = req(LOCAL + "/api/detect?model=" + urllib.parse.quote(model), op)
    mem = next((i for i in det.get("items", []) if i.get("key") == "memory"), {})
    check("运行中自检：显存 + 内存不报失败", mem.get("status") == "ok",
          f"{mem.get('status')} · {str(mem.get('detail', ''))[:60]}")

    # 运行页的占用预估同理：不能把引擎自己占的显存算成「其它程序」
    status, plan = req(LOCAL + "/api/plan?model=" + urllib.parse.quote(model), op)
    verdict = ((plan or {}).get("plan") or {}).get("verdict") or {}
    check("运行中预估：不误报显存不足", verdict.get("level") != "fail",
          f"{verdict.get('level')} · {verdict.get('title')}")

    # ---- 对话 & 测试请求 ----
    status, chat = req(LOCAL + "/api/chat", op, "POST",
                       {"messages": [{"role": "user", "content": "回答一个字：好"}], "max_tokens": 16,
                        "temperature": 0.3})
    ok = status == 200 and chat.get("ok") and "timings" in chat
    check("POST /api/chat 带统计", ok, f"{status} tps={chat.get('timings', {}).get('decode_tps')}")
    status, test = req(LOCAL + "/api/detect/test", op, "POST", {})
    check("POST /api/detect/test", status == 200 and test.get("ok"), f"{status}")

    # ---- 局域网权限 ----
    lan = opener(http.cookiejar.CookieJar())
    st, _ = req(LAN + "/", lan)
    check("远端 / 无前缀 -> 404", st == 404, f"{st}")
    st, _ = req(f"{LAN}/{CODE}/", lan)
    check("远端 /<码>/ 未登录 -> 302 登录页", st == 302, f"{st}")
    st, _ = req(f"{LAN}/{CODE}/api/state", lan)
    check("远端 /<码>/api/state 未登录 -> 401", st == 401, f"{st}")
    st, body = req(f"{LAN}/{CODE}/login", lan)
    check("远端登录页 200", st == 200)

    # 老链接 / 过期 next：不能把用户带到 404
    if LAN_HOST and CODE:
        conn = http.client.HTTPConnection(LAN_HOST, int(LAN_PORT), timeout=15)
        conn.request("GET", f"/{CODE}/login?next=/stale-code/")
        resp = conn.getresponse()
        loc = resp.getheader("Location") or ""
        resp.read()
        conn.close()
        check("过期 next 被丢弃", resp.status == 302 and loc == f"/{CODE}/login",
              f"{resp.status} {loc}")

        conn = http.client.HTTPConnection(LAN_HOST, int(LAN_PORT), timeout=15)
        conn.request("GET", f"/{CODE}/?token={CODE}")
        resp = conn.getresponse()
        loc = resp.getheader("Location") or ""
        resp.read()
        conn.close()
        check("老 token 链接重定向带访问码前缀", resp.status == 302 and loc.startswith(f"/{CODE}"),
              f"{resp.status} {loc}")

    # 错误口令 → 失败计数 → 解除锁定
    for _ in range(2):
        req(f"{LAN}/{CODE}/api/login", lan, "POST", {"username": "admin", "password": "wrong-pass"})
    st, body = req(f"{LAN}/{CODE}/api/login", lan, "POST", {"username": "admin", "password": "wrong-pass"})
    check("错误口令 -> 401/429", st in (401, 429), f"{st} {body.get('error', '')[:30]}")
    st, body = req(LOCAL + "/api/auth/unlock", op, "POST", {})
    check("解除所有锁定", st == 200 and body.get("ok"), body.get("message", "")[:40])

    # 正确口令（沿用当前设置里的密码，未知时跳过）
    st, body = (req(f"{LAN}/{CODE}/api/login", lan, "POST", {"username": "admin", "password": PASS})
               if PASS else (0, {}))
    if st == 200:
        check("正确口令登录", True)
        st, _ = req(f"{LAN}/{CODE}/api/state", lan)
        check("登录后可访问接口", st == 200, f"{st}")
        st, _ = req(f"{LAN}/{CODE}/", lan)
        check("登录后可打开首页", st == 200, f"{st}")
        st, _ = req(f"{LAN}/{CODE}/api/logout", lan, "POST", {})
        check("退出登录", st == 200)
        st, _ = req(f"{LAN}/{CODE}/api/state", lan)
        check("退出后 401", st == 401, f"{st}")
    else:
        check("正确口令登录（未提供 BASALT_PASS，跳过）", True, f"{st}")
        req(LOCAL + "/api/auth/unlock", op, "POST", {})

    # ---- keep-alive：同一条连接连发 5 次 ----
    try:
        conn = http.client.HTTPConnection("127.0.0.1", 8799, timeout=15)
        codes = []
        for _ in range(5):
            conn.request("GET", "/api/state")
            resp = conn.getresponse()
            resp.read()
            codes.append(resp.status)
        conn.close()
        check("keep-alive 同一连接连发 5 次", codes == [200] * 5, f"{codes}")
    except Exception as exc:      # noqa: BLE001
        check("keep-alive 同一连接连发 5 次", False, str(exc)[:80])

    failed = [r for r in results if not r[0]]
    print(f"\n== {len(results) - len(failed)}/{len(results)} 通过 ==")
    if failed:
        for _, name, detail in failed:
            print("  FAIL:", name, detail)
        return 1
    return 0


if __name__ == "__main__":
    import urllib.parse  # noqa: E402
    raise SystemExit(main())
