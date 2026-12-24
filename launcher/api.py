"""Basalt 启动器：本地 HTTP API 与静态页面。"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import engine as eng
from . import engines as engm
from . import fixers
from . import window as winmod
from . import __version__ as LAUNCHER_VERSION
from . import hub
from . import models as mod
from . import net
from . import probe
from . import planner
from . import recommend
from . import pyenv
from . import settings as cfg
from . import telemetry
from . import auth as login
from . import autostart

HEARTBEAT = {"t": time.time(), "seen": False}
QUIT = threading.Event()
_MACHINE_CACHE = {"t": 0.0, "data": None}
_VERSION_CACHE = {"t": 0.0, "value": "", "key": ""}
_MODEL_CACHE: dict = {}
_SERVER: ThreadingHTTPServer | None = None

def public_settings(settings: dict) -> dict:
    """给前端看的设置：口令散列这类东西不下发。"""
    out = dict(settings or {})
    out.pop("auth_pass", None)
    out["password_set"] = login.password_is_set((settings or {}).get("auth_pass") or "")
    return out


def same_secret(given: str, expected: str) -> bool:
    """定长比较；按 UTF-8 字节比，避免 secret 里出现非 ASCII 时 compare_digest 抛 TypeError。"""
    try:
        return secrets.compare_digest(given.encode("utf-8"), expected.encode("utf-8"))
    except Exception:      # noqa: BLE001
        return False


DIALOG_SCRIPT = r"""
import json, sys, tkinter as tk
from tkinter import filedialog
mode = sys.argv[1]
root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)
if mode == 'dir':
    p = filedialog.askdirectory(parent=root, title='选择文件夹')
elif mode == 'zip':
    p = filedialog.askopenfilename(
        parent=root, title='选择引擎安装包',
        filetypes=[('Zip 压缩包', '*.zip'), ('所有文件', '*.*')])
else:
    p = filedialog.askopenfilename(
        parent=root, title='选择 Basalt 模型文件',
        filetypes=[('Basalt 模型', '*.basalt'), ('所有文件', '*.*')])
root.destroy()
print(json.dumps({'path': p or ''}))
"""


def machine_info() -> dict:
    now = time.time()
    if _MACHINE_CACHE["data"] and now - _MACHINE_CACHE["t"] < 3.0:
        return _MACHINE_CACHE["data"]
    mem = probe.memory_info()
    data = {
        "cpu": probe.cpu_name(),
        "cores": os.cpu_count(),
        "ram_total": mem["total"],
        "ram_available": mem["available"],
        "gpus": probe.gpu_list(),
    }
    _MACHINE_CACHE.update({"t": now, "data": data})
    return data


def engine_version(settings: dict) -> str:
    """basalt.exe --version 的版本号（缓存 60 秒）。"""
    now = time.time()
    version = ""
    exe = cfg.engine_bin(settings)
    try:
        key = f"{exe}::{exe.stat().st_mtime_ns}" if exe.exists() else ""
    except OSError:
        key = ""
    if _VERSION_CACHE["value"] and _VERSION_CACHE.get("key") == key and now - _VERSION_CACHE["t"] < 60:
        return _VERSION_CACHE["value"]
    if exe.exists():
        try:
            proc = subprocess.run([str(exe), "--version"], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=10,
                                  creationflags=0x08000000 if os.name == "nt" else 0)
            raw = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
            if raw:
                version = raw[0].strip().lstrip("v")
        except Exception:      # noqa: BLE001
            version = ""
    _VERSION_CACHE.update({"t": now, "value": version, "key": key})
    return version


def model_meta(settings: dict) -> dict:
    """当前模型的体积/格式（按 路径+mtime 缓存，避免每次轮询都读文件）。"""
    path = settings.get("last_model") or ""
    if not path:
        return {"path": "", "exists": False, "size": 0, "version": None, "valid": False, "name": ""}
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {"path": path, "exists": False, "size": 0, "version": None, "valid": False, "name": Path(path).name}
    key = f"{path}|{mtime}"
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]
    info = mod.file_info(Path(path))
    data = {
        "path": path,
        "name": info.get("name") or Path(path).stem,
        "exists": True,
        "size": info.get("size", 0),
        "version": info.get("version"),
        "valid": info.get("valid", False),
        "error": info.get("error", ""),
    }
    if len(_MODEL_CACHE) > 16:
        _MODEL_CACHE.clear()
    _MODEL_CACHE[key] = data
    return data


POWERSHELL_DIALOG = r"""
Add-Type -AssemblyName System.Windows.Forms | Out-Null
$mode = $env:BASALT_PICK_MODE
if ($mode -eq 'dir') {
    $d = New-Object System.Windows.Forms.FolderBrowserDialog
    $d.Description = 'Select folder'
    $kind = 'dir'
} else {
    $d = New-Object System.Windows.Forms.OpenFileDialog
    if ($mode -eq 'zip') {
        $d.Title = 'Select engine package'
        $d.Filter = 'Zip archive (*.zip)|*.zip|All files (*.*)|*.*'
    } else {
        $d.Title = 'Select Basalt model'
        $d.Filter = 'Basalt model (*.basalt)|*.basalt|All files (*.*)|*.*'
    }
    $kind = 'file'
}
if ($env:BASALT_PICK_TEST -eq '1') {
    Write-Output ("KIND=" + $kind)
    if ($kind -eq 'file') { Write-Output ("FILTER=" + $d.Filter); Write-Output ("TITLE=" + $d.Title) }
    exit
}
if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
    if ($d.FileName) { Write-Output $d.FileName } elseif ($d.SelectedPath) { Write-Output $d.SelectedPath }
}
"""


def _pick_with_powershell(mode: str) -> str:
    """exe 形态下用系统 PowerShell 弹 WinForms 对话框，不依赖 tkinter。"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", POWERSHELL_DIALOG],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
            env={**os.environ, "BASALT_PICK_MODE": mode},
        )
    except Exception:      # noqa: BLE001
        return ""
    return (proc.stdout or "").strip().splitlines()[-1].strip() if proc.stdout else ""


def pick_path(mode: str) -> str:
    if getattr(sys, "frozen", False):
        return _pick_with_powershell(mode)
    try:
        proc = subprocess.run([sys.executable, "-c", DIALOG_SCRIPT, mode],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    except Exception:      # noqa: BLE001
        return ""
    for line in (proc.stdout or "").strip().splitlines()[::-1]:
        try:
            return json.loads(line).get("path", "")
        except json.JSONDecodeError:
            continue
    return ""


class Handler(BaseHTTPRequestHandler):
    server_version = "BasaltLauncher/1.0"
    protocol_version = "HTTP/1.1"

    # ---------- 工具 ----------
    def handle_one_request(self) -> None:
        """浏览器关掉 keep-alive 连接时别打印整段 traceback。"""
        try:
            super().handle_one_request()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            self.close_connection = True

    def _json(self, payload, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _err(self, message: str, code: int = 400) -> None:
        self._json({"ok": False, "error": message}, code)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:      # noqa: BLE001
            return {}

    # ---------- 局域网访问控制 ----------
    def _remote(self) -> bool:
        return self.client_address[0] not in ("127.0.0.1", "::1")

    # 登录页自己能用的资源；其余一律要过闸门
    PUBLIC_PAGES = (
        "/login", "/login.html", "/login.js", "/style.css", "/i18n.js",
        "/logo.svg", "/icon.ico", "/icon-256.png", "/icon-512.png", "/favicon.ico",
    )

    def _redirect(self, location: str, session: str = "", hours: float = 24) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        if session:
            self.send_header(
                "Set-Cookie",
                f"{login.SESSION_COOKIE}={session}; Path={self._prefix or '/'}; "
                f"HttpOnly; SameSite=Lax; Max-Age={int(hours * 3600)}")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _gate_page(self, path: str, query: dict) -> bool:
        """返回 True 表示已经处理（发了重定向），调用方直接 return。"""
        if path in self.PUBLIC_PAGES or path.startswith("/i18n/"):
            return False
        current = cfg.load()
        if not self._remote() or not current.get("web_lan"):
            return False                     # 本机 / 没开局域网
        if login.session_valid(self._session_token()):
            return False                     # 已有会话

        expected = (current.get("web_token") or "").strip()
        token = (query.get("token") or [""])[0].strip()
        if token and expected and same_secret(token, expected):
            # 老链接：验过就给会话，并把地址栏里的 token 抹掉
            hours = float(current.get("session_hours") or 24)
            self._redirect(self._url(path), login.new_session(hours), hours)
            return True

        self._redirect(self._url("/login") + "?next=" + urllib.parse.quote(self._url(path)))
        return True

    def _code_prefix(self) -> str:
        current = cfg.load()
        code = (current.get("web_token") or "").strip()
        if not code or not current.get("web_lan"):
            return ""
        return "/" + code

    def _resolve_path(self, raw: str) -> tuple[str | None, str]:
        """把 /<code>/xxx 剥成 /xxx；远端拿不到正确前缀就返回 (None, "")。"""
        prefix = self._code_prefix()
        if not prefix:
            return raw, ""
        if raw == prefix or raw.startswith(prefix + "/"):
            rest = raw[len(prefix):] or "/"
            return rest, prefix
        if not self._remote():
            return raw, ""          # 本机也能用/不用前缀
        return None, ""

    def _url(self, rest: str) -> str:
        rest = rest if rest.startswith("/") else "/" + rest
        prefix = getattr(self, "_prefix", "") or ""
        return prefix + rest if prefix else rest

    def _cookies(self) -> dict:
        raw = self.headers.get("Cookie") or ""
        out = {}
        for part in raw.split(";"):
            if "=" in part:
                key, value = part.split("=", 1)
                out[key.strip()] = urllib.parse.unquote(value.strip())
        return out

    def _session_token(self) -> str:
        token = self.headers.get("X-Basalt-Session") or ""
        if not token:
            token = self._cookies().get(login.SESSION_COOKIE, "")
        return token.strip()

    def _authorized(self) -> bool:
        """本机免登录；远端只看会话 cookie。"""
        current = cfg.load()
        if not self._remote():
            return True
        if not current.get("web_lan"):
            return True
        return login.session_valid(self._session_token())

    def _require_auth(self) -> bool:
        if self._authorized():
            return True
        self._json({"ok": False, "auth_required": True, "error": "需要登录"}, 401)
        return False

    def _static(self, rel: str) -> None:
        rel = rel.lstrip("/")
        if not rel:
            rel = "index.html"
        elif rel in ("login", "login/"):
            rel = "login.html"
        try:
            target = (cfg.WEB_DIR / rel).resolve()
            inside = target.is_relative_to(cfg.WEB_DIR.resolve())
        except OSError:
            self.send_error(404, "not found")
            return
        if not inside or not target.is_file():
            self.send_error(404, "not found")
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):        # 静音，避免刷屏
        pass

    # ---------- GET ----------
    def do_GET(self):        # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path, self._prefix = self._resolve_path(parsed.path)
        if path is None:
            self.send_error(404, "not found")      # 不知道访问码的人：这里什么都没有
            return
        query = urllib.parse.parse_qs(parsed.query)
        settings = cfg.load()

        if path == "/api/session":
            current = cfg.load()
            authed = not self._remote() or not current.get("web_lan") or login.session_valid(self._session_token()) or self._authorized()
            self._json({
                "ok": True,
                "local": not self._remote(),
                "lan": bool(current.get("web_lan")),
                "authenticated": bool(authed),
                "user": current.get("auth_user") or "admin",
                "sessions": login.session_count(),
                "locale": current.get("locale") or "auto",
                "launcher_version": LAUNCHER_VERSION,
            })
            return

        if path.startswith("/api/"):
            if not self._require_auth():
                return
        else:
            if path in ("/login", "/login.html") and self._remote() \
                    and cfg.load().get("web_lan") and login.session_valid(self._session_token()):
                self._redirect(self._url("/"))
                return
            # 登录页带着过期的 next（旧访问码/旧页面）时，登录后会跳到 404；
            # 这里直接把它丢掉，重定向到干净的登录页。
            if path in ("/login", "/login.html") and self._remote() and self._prefix:
                nxt = (query.get("next") or [""])[0]
                if nxt and not (nxt == self._prefix or nxt.startswith(self._prefix + "/")):
                    self._redirect(self._url("/login"))
                    return
            if self._gate_page(path, query):
                return

        if path == "/api/state":
            status = eng.manager.status(settings)
            port = _SERVER.server_address[1] if _SERVER else int(settings.get("ui_port") or 8799)
            self._json({
                "ok": True,
                "engine": status,
                "machine": machine_info(),
                "settings": public_settings(settings),
                "engine_version": engine_version(settings),
                "model_meta": model_meta(settings),
                "python_env": {
                    k: pyenv.resolve().get(k)
                    for k in ("path", "source", "version", "deps_ok", "missing")
                },
                "autostart": {"enabled": autostart.enabled(), "command": autostart.current()},
                "web": {
                    "lan": bool(settings.get("web_lan")),
                    "token": str(settings.get("web_token") or ""),
                    "port": port,
                    "urls": net.lan_urls(port, str(settings.get("web_token") or "")) if settings.get("web_lan") else [],
                    "remote": self._remote(),
                },
                "launcher_version": LAUNCHER_VERSION,
                "data_dir": str(cfg.DATA_DIR),
                "version": LAUNCHER_VERSION,
            })
            return
        if path == "/api/models":
            self._json({"ok": True, "models": mod.scan(settings),
                        "settings": public_settings(settings)})
            return
        if path == "/api/window":
            ok, info = winmod.native_available()
            self._json({"ok": True, "available": ok, "webview2": info,
                        "mode": str((settings or {}).get("window_mode") or "webview")})
            return
        if path == "/api/fix/status":
            self._json({"ok": True, **fixers.status()})
            return
        if path == "/api/engines":
            self._json({
                "ok": True,
                "root": str(engm.repo_root(settings)),
                "mirrors": engm.MIRRORS,
                "engines": engm.scan(settings),
                "active": engm.active_engine(settings),
                "update": engm.cached_update(),
                "download": engm.download_status(),
                "hidden": len(engm._load_registry()["hidden"]),
            })
            return
        if path == "/api/engines/check":
            force = (query.get("force") or ["0"])[0] in ("1", "true")
            self._json({"ok": True, "update": engm.check_update(settings, force=force)})
            return
        if path == "/api/engines/download/status":
            self._json({"ok": True, "download": engm.download_status()})
            return
        if path == "/api/logs":
            after = int(query.get("after", ["0"])[0] or 0)
            self._json({"ok": True, **eng.manager.logs(after)})
            return
        if path == "/api/detect":
            model = query.get("model", [""])[0] or settings.get("last_model", "")
            if not model:
                rows = [r for r in mod.scan(settings) if r.get("exists")]
                model = rows[0]["path"] if rows else ""
            self._json({"ok": True, **probe.detect(settings, model)})
            return
        if path == "/api/settings":
            self._json({"ok": True, "settings": public_settings(settings)})
            return
        if path == "/api/net":
            self._json({"ok": True, "ips": cfg.local_ipv4()})
            return
        if path == "/api/hw":
            self._json({"ok": True, **telemetry.snapshot()})
            return
        if path == "/api/hot-models":
            token = str(settings.get("modelscope_token") or "")
            source = str(settings.get("model_source") or "huggingface")
            force = (query.get("refresh") or ["0"])[0] in ("1", "true")
            result = hub.hot_models(token, source=source, force=force)
            self._json({"ok": True, **result, "token_set": bool(token), "requested": source})
            return
        if path == "/api/plan":
            model = (query.get("model") or [settings.get("last_model") or ""])[0]
            if not model:
                self._json({"ok": False, "error": "还没有选模型"})
                return
            overrides = {}
            for key in ("ctx", "kv", "max_running", "vram_reserve_mib", "ram_reserve_mib",
                        "resident_budget_gib", "expert_cache", "kv_resident",
                        "gpu", "gpu_mode", "peer_reserve_mib"):
                value = query.get(key, [None])[0]
                if value not in (None, ""):
                    overrides[key] = value
            self._json({"ok": True, "plan": planner.plan(settings, model, overrides)})
            return
        if path == "/api/recommend":
            model = (query.get("model") or [settings.get("last_model") or ""])[0]
            if not model:
                self._json({"ok": True, "preset": None})
                return
            hw = telemetry.snapshot()
            gpus = hw.get("gpus") or []
            by_index = {int(g.get("index", 0)): g for g in gpus}
            spec = str((query.get("gpu") or [settings.get("gpu") or "0"])[0]).strip()
            chosen: list[dict] = []
            if spec.lower() == "all":
                chosen = list(gpus)
            else:
                for part in spec.split(","):
                    try:
                        idx = int(part.strip())
                    except ValueError:
                        continue
                    g = by_index.get(idx)
                    if g is not None and g not in chosen:
                        chosen.append(g)
            if not chosen and gpus:
                chosen = [gpus[0]]
            per_gpu_gib = [(g.get("vram_total_mib") or 0) / 1024 for g in chosen]
            gpu_ids = [int(g.get("index", i)) for i, g in enumerate(chosen)]
            mem = hw.get("memory") or {}
            ram_gib = mem.get("total", 0) / 1024 ** 3
            ram_avail_gib = mem.get("available", 0) / 1024 ** 3
            info = mod.file_info(Path(model)) if Path(model).exists() else {}
            name = info.get("name") or Path(model).stem
            if len(chosen) >= 2:
                preset = recommend.suggest_multi(name, per_gpu_gib, ram_gib,
                                                 ram_avail_gib, gpu_ids)
            else:
                preset = recommend.suggest(name, per_gpu_gib[0] if per_gpu_gib else 0,
                                           ram_gib, ram_avail_gib)
            self._json({"ok": True, "preset": preset,
                        "hw": {"vram_gib": round(sum(per_gpu_gib), 1),
                               "vram_per_gpu_gib": [round(v, 1) for v in per_gpu_gib],
                               "gpu_count": len(chosen), "gpu_ids": gpu_ids,
                               "ram_gib": round(ram_gib, 1),
                               "ram_avail_gib": round(ram_avail_gib, 1)}})
            return

        if path == "/api/scan-paths":
            self._json({"ok": True, "paths": probe.scan_paths(settings)})
            return
        if path == "/api/engine-stats":
            key = eng.manager.api_key or str(settings.get("api_key") or "")
            data = telemetry.engine_metrics(eng.manager.base_url(), key)
            data["running"] = bool(data.get("ok"))
            # experts_map 里的 recent 是直方图，界面用不到，省点带宽
            emap = data.get("experts_map") or {}
            if emap.pop("recent", None) is not None:
                data["experts_map"] = emap
            self._json({"ok": True, **data})
            return
        if path == "/api/data-dir":
            self._json({"ok": True, "path": str(cfg.DATA_DIR)})
            return

        if path.startswith("/api/"):
            self.send_error(404, "unknown api")
            return
        self._static(path)

    # ---------- POST ----------
    def do_POST(self):       # noqa: N802
        path, self._prefix = self._resolve_path(urllib.parse.urlparse(self.path).path)
        if path is None:
            self.send_error(404, "not found")
            return
        body = self._body()
        settings = cfg.load()

        if path == "/api/fix/run":
            target = str(body.get("target") or "").strip()
            ok, message = fixers.start(target, settings)
            self._json({"ok": ok, "message": message, "error": "" if ok else message},
                       200 if ok else 409)
            return

        if path == "/api/login":
            current = cfg.load()
            ip = self.client_address[0]
            max_fails = int(current.get("login_max_fails") or 5)
            lock_seconds = int(current.get("login_lock_minutes") or 30) * 60
            wait = login.locked_for(ip, max_fails, lock_seconds)
            if wait > 0:
                minutes = max(1, int(wait // 60) + (1 if wait % 60 else 0))
                self._json({"ok": False, "auth_required": True,
                            "error": f"失败次数达到上限，这个访问被锁定，约 {minutes} 分钟后自动解除"}, 429)
                return

            user = str(body.get("username") or "").strip()
            password = str(body.get("password") or "")
            if body.get("token"):
                # 访问码是路径前缀，不是密码；对外不解释
                login.note_failure(ip, max_fails, lock_seconds)
                self._json({"ok": False, "auth_required": True, "error": "用户名或密码不对"}, 401)
                return

            ok = False
            message = "登录失败"
            if True:
                stored = current.get("auth_pass") or ""
                if not login.password_is_set(stored):
                    # 不暴露"还没设密码"这种信息，对外一律是同一句
                    login.note_failure(ip, max_fails, lock_seconds)
                    self._json({"ok": False, "auth_required": True, "error": "用户名或密码不对"}, 401)
                    return
                if not password:
                    self._json({"ok": False, "auth_required": True, "error": "请输入密码"}, 401)
                    return
                if not user.isascii() or not password.isascii():
                    self._json({"ok": False, "auth_required": True,
                                "error": "用户名或密码里混进了全角字符（中文输入法），请切换到英文再输入"}, 401)
                    return
                ok = bool(user) and user == (current.get("auth_user") or "admin") \
                    and login.verify_password(password, stored)
                message = "已登录" if ok else "用户名或密码不对"

            if not ok:
                wait = login.note_failure(ip, max_fails, lock_seconds)
                suffix = ("，失败次数达到上限，已锁定 "
                          f"{max(1, int(wait // 60) + (1 if wait % 60 else 0))} 分钟") if wait > 0 else ""
                self._json({"ok": False, "auth_required": True, "error": message + suffix}, 401)
                return

            login.clear_failures(ip)
            hours = float(current.get("session_hours") or 24)
            session = login.new_session(hours)
            payload = json.dumps({"ok": True, "message": message,
                                  "user": current.get("auth_user") or "admin"}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header(
                "Set-Cookie",
                f"{login.SESSION_COOKIE}={session}; Path={self._prefix or '/'}; "
                f"HttpOnly; SameSite=Lax; Max-Age={int(hours * 3600)}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
            return

        if path == "/api/logout":
            token = self._session_token()
            if token:
                login.drop_session(token)
            payload = json.dumps({"ok": True, "message": "已退出登录"}, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Set-Cookie",
                             f"{login.SESSION_COOKIE}=; Path={self._prefix or '/'}; "
                             "HttpOnly; SameSite=Lax; Max-Age=0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)
            return

        if path == "/api/heartbeat":
            HEARTBEAT["t"] = time.time()
            HEARTBEAT["seen"] = True
            self._json({"ok": True})
            return

        if path == "/api/web":
            enabled = bool(body.get("enabled"))
            token = str(body.get("token") or "").strip()
            if enabled and not token:
                token = secrets.token_hex(4)
            merged = dict(settings)
            merged["web_lan"] = enabled
            merged["web_token"] = token
            merged = cfg.save(merged)
            notes = []
            port = _SERVER.server_address[1] if _SERVER else int(merged.get("ui_port") or 8799)
            if enabled:
                ok_fw, msg = net.allow_port(port)
                if not ok_fw:
                    notes.append(msg)
            ok_bind, bind_msg = rebind()
            if not ok_bind:
                notes.append(bind_msg)
            self._json({
                "ok": True,
                "message": "已应用" + ("；" + "；".join(notes) if notes else ""),
                "settings": public_settings(merged),
                "web": {
                    "lan": enabled,
                    "token": token,
                    "port": port,
                    "urls": net.lan_urls(port, token) if enabled else [],
                },
            })
            return

        if path == "/api/models/pick":
            mode = str(body.get("mode") or "file")
            picked = pick_path(mode)
            self._json({"ok": bool(picked), "path": picked,
                        "error": "" if picked else "没有选择文件"})
            return

        if path == "/api/models/import":
            target = str(body.get("path") or "").strip()
            if not target:
                self._json({"ok": False, "error": "没有指定 .basalt 文件"}, 400)
                return
            ok, message, entry = mod.import_path(target)
            self._json({"ok": ok, "message": message, "model": entry,
                        "error": "" if ok else message}, 200 if ok else 400)
            return

        if path == "/api/models/remove":
            entry_id = str(body.get("id") or "")
            ok, message = mod.remove(entry_id, delete_file=bool(body.get("delete_file")))
            self._json({"ok": ok, "message": message,
                        "error": "" if ok else message}, 200 if ok else 400)
            return

        if path == "/api/models/reveal":
            target = str(body.get("path") or "").strip()
            if target and Path(target).exists():
                subprocess.Popen(["explorer", "/select,", str(Path(target))])
                self._json({"ok": True})
                return
            self._json({"ok": False, "error": "文件不存在"}, 404)
            return

        if path == "/api/engines/check":
            force = bool(body.get("force"))
            self._json({"ok": True, "update": engm.check_update(settings, force=force)})
            return

        if path == "/api/engines/activate":
            target = str(body.get("path") or "").strip()
            if not target:
                self._json({"ok": False, "error": "没有指定引擎路径"}, 400)
                return
            ok, message = engm.activate(settings, target)
            if not ok:
                self._json({"ok": False, "error": message}, 400)
                return
            if eng.manager.running():
                self._json({"ok": False, "error": "引擎正在运行，请先停止再切换"}, 409)
                return
            merged = dict(settings)
            merged["engine_dir"] = target
            settings = cfg.save(merged)
            self._json({"ok": True, "message": f"已切换到引擎 v{message}",
                        "version": message, "settings": public_settings(settings),
                        "engines": engm.scan(settings)})
            return

        if path == "/api/engines/unhide":
            count = engm.clear_hidden()
            self._json({"ok": True, "message": f"已恢复 {count} 个被移除的引擎",
                        "engines": engm.scan(settings)})
            return

        if path == "/api/engines/remove":
            target = str(body.get("path") or "").strip()
            delete_files = bool(body.get("delete_files"))
            active = ""
            if (settings or {}).get("engine_dir"):
                try:
                    active = str(cfg.resolve_engine_dir(settings))
                except OSError:
                    active = ""
            if target and active and Path(target).exists() \
                    and Path(target).resolve() == Path(active).resolve():
                self._json({"ok": False, "error": "这是当前引擎，先切到别的版本再删除"}, 400)
                return
            if eng.manager.running():
                self._json({"ok": False, "error": "引擎正在运行，请先停止"}, 409)
                return
            ok, message = engm.remove(settings, target, delete_files)
            self._json({"ok": ok, "message": message, "error": "" if ok else message,
                        "engines": engm.scan(settings)}, 200 if ok else 400)
            return

        if path == "/api/engines/import":
            zip_path = str(body.get("zip") or "").strip()
            ok, message, installed = engm.import_zip(settings, zip_path)
            self._json({"ok": ok, "message": message, "model": installed,
                        "error": "" if ok else message,
                        "engines": engm.scan(settings)}, 200 if ok else 400)
            return

        if path == "/api/engines/download":
            version = str(body.get("version") or "").strip()
            ok, message = engm.start_download(settings, version)
            self._json({"ok": ok, "message": message, "error": "" if ok else message},
                       200 if ok else 409)
            return

        if path == "/api/engines/download/cancel":
            ok, message = engm.cancel_download()
            self._json({"ok": ok, "message": message, "error": "" if ok else message},
                       200 if ok else 409)
            return

        if path == "/api/engines/reveal":
            target = str(body.get("path") or "").strip()
            if target and Path(target).exists():
                subprocess.Popen(["explorer", "/select,", str(Path(target))])
                self._json({"ok": True})
                return
            self._json({"ok": False, "error": "目录不存在"}, 404)
            return

        if path == "/api/engine/start":
            target = str(body.get("path") or settings.get("last_model") or "")
            ok, message = eng.manager.start(settings, target)
            self._json({"ok": ok, "message": message,
                        "error": "" if ok else message}, 200 if ok else 400)
            return

        if path == "/api/engine/stop":
            ok, message = eng.manager.stop(settings)
            self._json({"ok": ok, "message": message,
                        "error": "" if ok else message}, 200 if ok else 400)
            return

        if path == "/api/engine/restart":
            target = str(body.get("path") or settings.get("last_model") or "")
            if eng.manager.running():
                eng.manager.stop(settings)
            ok, message = eng.manager.start(settings, target)
            self._json({"ok": ok, "message": message,
                        "error": "" if ok else message}, 200 if ok else 400)
            return

        if path == "/api/detect/test":
            result = eng.manager.test_request(settings)
            self._json({"ok": bool(result.get("ok")), "result": result,
                        "error": result.get("error", "")})
            return

        if path == "/api/chat":
            messages = body.get("messages") or []
            if not messages:
                self._json({"ok": False, "error": "没有对话内容"}, 400)
                return
            try:
                max_tokens = int(body.get("max_tokens") or 2048)
            except (TypeError, ValueError):
                max_tokens = 2048
            try:
                temperature = float(body.get("temperature"))
            except (TypeError, ValueError):
                temperature = 1.0
            payload = {
                "model": eng.manager.model_name or "model",
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "stream": False,
            }
            effort = str(body.get("effort") or "").strip()
            if effort:
                payload["reasoning_effort"] = effort
            started = time.time()
            api_key = eng.manager.api_key or str(settings.get("api_key") or "")
            model_name = eng.manager.model_name or "model"
            payload["model"] = model_name
            try:
                data = eng.http_json(f"{eng.manager.base_url()}/v1/chat/completions",
                                     api_key, timeout_post=900, payload=payload)
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    self._json({"ok": False,
                                "error": "API Key 与运行中的引擎不一致：重启引擎后生效"}, 502)
                    return
                self._json({"ok": False, "error": f"引擎返回 {exc.code}：{str(exc)[:160]}"}, 502)
                return
            except Exception as exc:      # noqa: BLE001
                hint = "引擎没在运行（或端口不通）"
                text = str(exc)
                self._json({"ok": False, "error": f"{hint}：{text[:200]}"}, 502)
                return
            choice = (data.get("choices") or [{}])[0]
            message = choice.get("message") or {}
            text = message.get("content") or ""
            reasoning = message.get("reasoning_content") or ""
            usage = data.get("usage") or {}
            raw = data.get("timings") or {}

            # 引擎给的是 llama.cpp 风格的字段，界面上用的是另一套名字，这里归一化
            prompt_n = raw.get("prompt_n") or usage.get("prompt_tokens") or 0
            pred_n = raw.get("predicted_n") or usage.get("completion_tokens") or 0
            prompt_ms = raw.get("prompt_ms") or 0
            pred_ms = raw.get("predicted_ms") or 0
            prompt_tps = raw.get("prompt_per_second") or (prompt_n / (prompt_ms / 1000) if prompt_ms else 0)
            decode_tps = raw.get("predicted_per_second") or (pred_n / (pred_ms / 1000) if pred_ms else 0)
            finish = choice.get("finish_reason", "") or ""
            self._json({
                "ok": True,
                "text": text or reasoning,
                "reasoning": reasoning,
                "finish": finish,
                "truncated": finish == "length",
                "seconds": round(time.time() - started, 2),
                "usage": usage,
                "timings": {
                    "ttft_ms": prompt_ms,                 # 首字延迟 ≈ 预填充耗时
                    "prompt_tps": round(prompt_tps, 1),
                    "decode_tps": round(decode_tps, 1),
                    "prompt_tokens": prompt_n,
                    "decode_tokens": pred_n,
                    "drafts": raw.get("draft_n") or 0,
                    "drafts_ok": raw.get("draft_n_accepted") or 0,
                    "total_ms": round((prompt_ms or 0) + (pred_ms or 0)),
                },
                "raw_timings": raw,
            })
            return

        if path == "/api/auth/unlock":
            current = cfg.load()
            max_fails = int(current.get("login_max_fails") or 5)
            lock_seconds = int(current.get("login_lock_minutes") or 30) * 60
            locked = login.locked_ips(max_fails, lock_seconds)
            login.clear_all_failures()
            message = (f"已解除 {len(locked)} 个访问的锁定：" + "、".join(locked[:5])
                       if locked else "当前没有被锁定的访问（失败计数也一并清零）")
            self._json({"ok": True, "message": message, "unlocked": len(locked)})
            return

        if path == "/api/settings":
            incoming = body.get("settings") or {}
            merged = dict(settings)
            merged.update({k: v for k, v in incoming.items()
                           if k in cfg.DEFAULTS and k not in ("auth_pass",)})
            new_password = str(body.get("password") or "")
            if new_password:
                if not new_password.isascii():
                    self._json({"ok": False, "error": "密码里混进了全角字符（中文输入法），请切换到英文再输入"}, 400)
                    return
                if len(new_password) < 8:
                    self._json({"ok": False, "error": "密码至少 8 位"}, 400)
                    return
                if str(body.get("password_confirm") or "") != new_password:
                    self._json({"ok": False, "error": "两次输入的密码不一致，未修改"}, 400)
                    return
                merged["auth_pass"] = login.hash_password(new_password)
                login.drop_all_sessions()          # 改密码后旧会话全部失效
                try:                               # 审计：万一被误改，日志里有时间戳和来源
                    _audit = cfg.DATA_DIR / "logs" / "launcher.log"
                    _audit.parent.mkdir(parents=True, exist_ok=True)
                    with _audit.open("a", encoding="utf-8") as fh:
                        fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} 登录密码被修改"
                                 f"（来源 {self.client_address[0]}，本机={not self._remote()}）\n")
                except Exception:                  # noqa: BLE001
                    pass
            if merged.get("lan") and not (merged.get("api_key") or "").strip():
                merged["api_key"] = os.urandom(12).hex()
            merged = cfg.save(merged)
            ok, note = autostart.apply(merged)
            self._json({"ok": True, "settings": public_settings(merged), "autostart": ok,
                        "message": "设置已保存" + (f"；{note}" if note else "")})
            return

        if path == "/api/settings/key":
            settings["api_key"] = os.urandom(12).hex()
            settings = cfg.save(settings)
            self._json({"ok": True, "settings": public_settings(settings), "message": "已生成新的 API Key"})
            return

        if path == "/api/clipboard":
            # 只有本机界面能改宿主剪贴板；远端浏览器用客户端自己的 Clipboard API
            if self._remote():
                self._json({"ok": False, "error": "remote"})
                return
            text = str(body.get("text") or "")
            if not text:
                self._json({"ok": False, "error": "没有可复制的内容"}, 400)
                return
            try:
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", "$input | Set-Clipboard"],
                    input=text, text=True, encoding="utf-8", errors="replace",
                    capture_output=True, timeout=15, creationflags=0x08000000)
                ok = proc.returncode == 0
                err = (proc.stderr or "").strip()[:200]
            except Exception as exc:      # noqa: BLE001
                ok, err = False, str(exc)[:200]
            self._json({"ok": ok, "error": "" if ok else (err or "写入剪贴板失败")})
            return

        if path == "/api/shutdown":
            self._json({"ok": True})
            threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0)), daemon=True).start()
            return

        if path == "/api/launcher/quit":
            # Graceful exit request for the background owner instance.  The main
            # loop sees QUIT and runs its finally block, which stops the engine.
            if self._remote():
                self._json({"ok": False, "error": "仅本机可以退出启动器"}, 403)
                return
            self._json({"ok": True})
            threading.Thread(target=lambda: (time.sleep(0.25), QUIT.set()), daemon=True).start()
            return

        self.send_error(404, "unknown api")


def serve(host: str, port: int) -> ThreadingHTTPServer:
    """起界面服务；host 为 0.0.0.0 时局域网可访问（需要访问码）。"""
    global _SERVER
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    _SERVER = httpd
    threading.Thread(target=httpd.serve_forever, name="http", daemon=True).start()
    return httpd


def rebind() -> tuple[bool, str]:
    """按当前设置重新绑定监听地址：切换局域网开关后立刻生效，不用重启启动器。"""
    global _SERVER
    current = cfg.load()
    host = "0.0.0.0" if current.get("web_lan") else "127.0.0.1"
    port = _SERVER.server_address[1] if _SERVER else int(current.get("ui_port") or 8799)
    if _SERVER is not None:
        try:
            _SERVER.shutdown()
            _SERVER.server_close()
        except Exception:      # noqa: BLE001
            pass
        _SERVER = None
    last = ""
    for _ in range(25):
        try:
            serve(host, port)
            return True, f"已监听 {host}:{port}"
        except OSError as exc:
            last = str(exc)
            time.sleep(0.2)
    try:
        serve("127.0.0.1", port)
    except OSError:
        pass
    return False, f"重新监听失败（{last}），已退回仅本机"


def local_url() -> str:
    port = _SERVER.server_address[1] if _SERVER else 8799
    return f"http://127.0.0.1:{port}/"
