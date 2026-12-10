"""Basalt 启动器入口：起本地服务 + 打开应用窗口。"""
from __future__ import annotations

import argparse
import ctypes
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from ctypes import wintypes
from pathlib import Path

from . import api
from . import engine as eng
from . import settings as cfg

TITLE = "Basalt 启动器"
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
PORT_FILE = cfg.DATA_DIR / "ui_port"
_MUTEX = None


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n"
    try:
        cfg.LOG_DIR.mkdir(parents=True, exist_ok=True)
        path = cfg.LOG_DIR / "launcher.log"
        fresh = not path.exists()
        with path.open("a", encoding="utf-8") as fh:
            if fresh:
                fh.write("\ufeff")      # 让记事本/PowerShell 正确识别 UTF-8
            fh.write(line)
    except OSError:
        pass


# ---------- 单实例 ----------
def acquire_single_instance() -> bool:
    """Windows 命名互斥体：同一登录会话里只允许一个启动器进程。"""
    global _MUTEX
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.windll.kernel32
    _MUTEX = kernel32.CreateMutexW(None, False, "Local\\BasaltLauncher.SingleInstance")
    ERROR_ALREADY_EXISTS = 183
    return kernel32.GetLastError() != ERROR_ALREADY_EXISTS


def window_size() -> tuple[int, int]:
    """按屏幕尺寸给窗口一个合适的大小：大屏更宽，小屏不超出可用区域。"""
    try:
        user32 = ctypes.windll.user32
        try:
            user32.SetProcessDPIAware()
        except Exception:      # noqa: BLE001
            pass
        sw = user32.GetSystemMetrics(0)      # SM_CXSCREEN：主屏宽（物理像素）
        sh = user32.GetSystemMetrics(1)
    except Exception:      # noqa: BLE001
        return 1380, 900
    width = max(900, min(1560, int(sw * 0.9)))
    height = max(640, min(1020, int(sh * 0.86)))
    return width, height


# ---------- 窗口 ----------
def app_windows() -> list:
    """当前屏幕上标题为「Basalt 启动器」的窗口列表。"""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    found: list = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value.strip() == TITLE:
                found.append(hwnd)
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    return found


def focus_window(hwnd) -> bool:
    """把已有窗口切到前台；SetForegroundWindow 被系统拒绝时换 SwitchToThisWindow，并闪一下任务栏。"""
    try:
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        if not user32.SetForegroundWindow(hwnd):
            try:
                user32.SwitchToThisWindow(hwnd, True)
            except Exception:      # noqa: BLE001
                pass
        try:
            user32.FlashWindow(hwnd, True)
        except Exception:      # noqa: BLE001
            pass
        return True
    except Exception:      # noqa: BLE001
        return False


def find_edge() -> str | None:
    for candidate in EDGE_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def open_window(url: str, settings: dict) -> subprocess.Popen | None:
    """已有窗口就切到前台；没有再开一个 Edge 应用窗口；Edge 打不开就退回默认浏览器。"""
    existing = app_windows()
    if existing:
        focus_window(existing[0])
        return None

    edge = find_edge()
    launched = None
    if edge:
        profile = cfg.DATA_DIR / "edge-profile"
        profile.mkdir(parents=True, exist_ok=True)
        width, height = window_size()
        args = [
            edge,
            f"--app={url}",
            f"--window-size={width},{height}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=msEdgeSidebarV2,Translate",
            "--disable-background-mode",
        ]
        try:
            launched = subprocess.Popen(args, close_fds=True)
        except OSError as exc:
            log(f"Edge 启动失败，改用默认浏览器：{exc}")

    deadline = time.time() + 6
    while time.time() < deadline:
        windows = app_windows()
        if windows:
            focus_window(windows[0])
            return launched
        time.sleep(0.3)

    log("没有等到 Edge 窗口，改用默认浏览器打开界面")
    webbrowser.open(url)
    return launched


# ---------- 端口 ----------
def port_busy(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def http_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=2.0) as resp:
            return resp.status == 200
    except Exception:      # noqa: BLE001
        return False


def running_port(settings: dict) -> int:
    """已有实例的端口：优先读上次写下的端口文件，其次用设置里的。"""
    try:
        saved = int(PORT_FILE.read_text(encoding="utf-8").strip())
        if http_ok(saved):
            return saved
    except (OSError, ValueError):
        pass
    return int(settings.get("ui_port") or 8799)


def pick_ui_port(preferred: int) -> int:
    for port in range(preferred, preferred + 12):
        if not port_busy(port):
            return port
    raise SystemExit("找不到空闲端口给启动器界面")


def main(argv=None) -> int:
    global _MUTEX
    parser = argparse.ArgumentParser(description="Basalt 启动器")
    parser.add_argument("--port", type=int, default=0, help="界面服务端口（默认取设置）")
    parser.add_argument("--no-window", action="store_true", help="只起服务，不打开窗口（调试/远程用）")
    parser.add_argument("--autostart", action="store_true",
                        help="开机自启模式：后台运行，不开窗口，也不因缺少界面心跳而退出")
    parser.add_argument("--keep-alive", action="store_true", help="没有窗口心跳也不退出")
    parser.add_argument("--open-only", action="store_true", help="只打开已有实例的窗口")
    args = parser.parse_args(argv)

    if args.autostart:
        args.no_window = True
        args.keep_alive = True

    cfg.ensure_dirs()
    settings = cfg.load()

    first = acquire_single_instance()
    if args.open_only:
        port = args.port or running_port(settings)
        if not args.no_window:
            open_window(f"http://127.0.0.1:{port}/", settings)
        return 0

    if not first:
        port = args.port or running_port(settings)
        log(f"已有实例在运行（端口 {port}），直接开窗口")
        if not args.no_window:
            open_window(f"http://127.0.0.1:{port}/", settings)
        return 0

    preferred = args.port or int(settings.get("ui_port") or 8799)
    port = pick_ui_port(preferred)
    if port != preferred:
        log(f"端口 {preferred} 被别的程序占用，界面改用 {port}")
    bind_host = "0.0.0.0" if settings.get("web_lan") else "127.0.0.1"
    api.serve(bind_host, port)
    log(f"界面监听 {bind_host}:{port}" + ("（局域网可访问，需要访问码）" if settings.get("web_lan") else ""))
    try:
        PORT_FILE.write_text(str(port), encoding="utf-8")
    except OSError:
        pass
    url = f"http://127.0.0.1:{port}/"
    log(f"启动器界面就绪：{url}")

    # 自启项跟着当前路径走一边：换目录/换 Python 后仍然有效
    if settings.get("autostart"):
        try:
            from . import autostart as _autostart
            _ok, _msg = _autostart.apply(settings)
            log(_msg)
        except Exception as exc:      # noqa: BLE001
            log(f"自启项同步失败：{exc}")

    # 启动后自动运行指定模型
    auto_model = (settings.get("auto_model") or "").strip()
    if auto_model and not eng.manager.running():
        if Path(auto_model).exists():
            ok, message = eng.manager.start(settings, auto_model)
            log(f"自动运行模型 {Path(auto_model).name}：{message}")
        else:
            log(f"自动运行模型失败：文件不存在 {auto_model}")

    if not args.no_window:
        open_window(url, settings)
        log("窗口已打开")

    # 窗口进程的退出不能当“窗口关了”：Edge 用 --app 启动时会把请求交给已存在的浏览器进程，
    # 自己立刻退出。真正的判据是页面心跳——窗口关掉后心跳就停了。
    watchdog = int(settings.get("watchdog_seconds") or 0)
    started = time.time()
    try:
        while True:
            time.sleep(1.0)
            if args.keep_alive or args.no_window or watchdog <= 0:
                continue
            now = time.time()
            if api.HEARTBEAT["seen"]:
                if now - api.HEARTBEAT["t"] > watchdog:
                    # 浏览器会把隐藏页面的定时器降到每分钟甚至更慢，光看心跳会误判「窗口关了」。
                    # 只要窗口还在，就说明人没关它：刷新时间戳继续跑。
                    if app_windows():
                        api.HEARTBEAT["t"] = now
                        continue
                    log(f"窗口已关闭（心跳停了 {watchdog} 秒以上），启动器退出")
                    break
            elif now - started > max(watchdog * 3, 120):
                if app_windows():
                    started = now
                    continue
                log("界面一直没有连上，启动器退出")
                break
    except KeyboardInterrupt:
        log("收到 Ctrl+C")
    finally:
        # 退出时重新读一次设置：用户可能在界面上改过「关闭启动器时停止引擎」
        try:
            current = cfg.load()
        except Exception:      # noqa: BLE001
            current = settings
        if eng.manager.running():
            if current.get("stop_engine_on_exit", True):
                log("退出：停止引擎")
                eng.manager.stop(current)
            else:
                log("退出：保留引擎继续运行（引擎仍在提供 API）")
    log("已退出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
