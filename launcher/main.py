"""Basalt 启动器入口：起本地服务 + 打开应用窗口。"""
from __future__ import annotations

import argparse
import ctypes
import socket
import sys
import time
import urllib.request
from pathlib import Path

from . import api
from . import engine as eng
from . import settings as cfg
from . import window as winmod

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


def show_existing_window(port: int, settings: dict) -> None:
    """已有实例在跑、但还没有窗口（例如 --autostart）：按配置把界面打开。"""
    windows = winmod.app_windows(include_hidden=True)
    if windows:
        winmod.focus_window(windows[0])
        return
    mode = str((settings or {}).get("window_mode") or "webview").strip().lower()
    if mode == "none":
        return
    url = f"http://127.0.0.1:{port}/"
    if mode == "edge":
        winmod.open_edge(url, settings)
        return
    try:
        winmod.open_window(url, settings)
    except Exception as exc:      # noqa: BLE001
        log(f"窗口打开失败：{exc}，改用默认浏览器")
        winmod.open_browser(url)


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
                        help="开机自启模式：窗口隐藏到系统托盘，不因缺少界面心跳而退出")
    parser.add_argument("--keep-alive", action="store_true", help="没有窗口心跳也不退出")
    parser.add_argument("--open-only", action="store_true", help="只打开已有实例的窗口")
    args = parser.parse_args(argv)

    if args.autostart:
        args.keep_alive = True

    winmod.enable_dpi_awareness()
    cfg.ensure_dirs()
    settings = cfg.load()

    first = acquire_single_instance()
    if args.open_only:
        port = args.port or running_port(settings)
        if not args.no_window:
            show_existing_window(port, settings)
        return 0

    if not first:
        port = args.port or running_port(settings)
        log(f"已有实例在运行（端口 {port}），打开窗口")
        if not args.no_window:
            show_existing_window(port, settings)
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

    window_kind = "none"
    try:
        if args.autostart:
            window_kind = winmod.open_tray(url, settings)
            if window_kind == "webview":
                log("窗口已关闭")
        elif not args.no_window:
            try:
                window_kind = winmod.open_window(url, settings)
            except Exception as exc:      # noqa: BLE001
                log(f"窗口打开失败：{exc}，改用默认浏览器")
                window_kind = winmod.open_browser(url)
            if window_kind == "webview":
                log("窗口已关闭")
            else:
                log(f"窗口已打开（{window_kind}）")

        keep_alive_mode = args.keep_alive or args.no_window or window_kind == "none"
        if window_kind != "webview":
            # Edge / 浏览器模式下只能靠页面心跳判断窗口是否关闭
            watchdog = int(settings.get("watchdog_seconds") or 0)
            if window_kind == "browser" and watchdog > 0:
                # 后台标签页的定时器会被浏览器降频到约 1 分钟一次，阈值太小会误判为关窗
                watchdog = max(watchdog, 120)
            started = time.time()
            while True:
                if api.QUIT.is_set():
                    log("收到退出请求，关闭启动器")
                    break
                time.sleep(1.0)
                if keep_alive_mode or watchdog <= 0:
                    continue
                now = time.time()
                if api.HEARTBEAT["seen"]:
                    if now - api.HEARTBEAT["t"] > watchdog:
                        # 浏览器会把隐藏页面的定时器降到每分钟甚至更慢，光看心跳会误判「窗口关了」。
                        # 只要窗口还在，就说明人没关它：刷新时间戳继续跑。
                        if winmod.app_windows():
                            api.HEARTBEAT["t"] = now
                            continue
                        log(f"窗口已关闭（心跳停了 {watchdog} 秒以上），启动器退出")
                        break
                elif now - started > max(watchdog * 3, 120):
                    if winmod.app_windows():
                        started = now
                        continue
                    log("界面一直没有连上，启动器退出")
                    break
    except KeyboardInterrupt:
        log("收到 Ctrl+C")
    finally:
        # 退出路径（关闭窗口、托盘菜单退出、Ctrl+C、窗口看门狗）都释放启动器打开的引擎。
        try:
            current = cfg.load()
        except Exception:      # noqa: BLE001
            current = settings
        if eng.manager.running():
            log("退出：停止引擎并释放大模型资源")
            eng.manager.stop(current)
    log("已退出")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
