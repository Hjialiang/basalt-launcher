"""启动器窗口层：优先 WebView2 原生窗口，回退 Edge 应用窗口 / 默认浏览器。"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path

from . import settings as cfg

TITLE = "Basalt 启动器"
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
WEBVIEW2_KEYS = [
    (r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "pv"),
    (r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "pv"),
]


def log(message: str) -> None:
    from .main import log as _log      # 延迟导入，避免循环依赖
    _log(message)


# ---------- DPI ----------
def enable_dpi_awareness() -> None:
    """进程级 per-monitor DPI 感知。

    不设置的话，WebView2 会按显示器 DPI（例如 300%）渲染，而窗口按虚拟化的
    96 DPI 尺寸创建，页面会被放大三倍、只露出左上角。
    """
    if sys.platform != "win32":
        return
    try:
        # PER_MONITOR_DPI_AWARE：成功时返回 S_OK(0)
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return
    except Exception:      # noqa: BLE001
        pass
    try:
        # PER_MONITOR_AWARE_V2
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:      # noqa: BLE001
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:      # noqa: BLE001
        pass


def dpi_scale() -> float:
    if sys.platform != "win32":
        return 1.0
    try:
        return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
    except Exception:      # noqa: BLE001
        return 1.0


def window_size() -> tuple[int, int]:
    """窗口尺寸（DIP）：大屏更宽，小屏不超出可用区域。"""
    try:
        user32 = ctypes.windll.user32
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
    except Exception:      # noqa: BLE001
        return 1380, 900
    scale = dpi_scale()
    sw_dip = sw / scale
    sh_dip = sh / scale
    width = max(900, min(1560, int(sw_dip * 0.9)))
    height = max(640, min(1020, int(sh_dip * 0.86)))
    return width, height


def app_windows() -> list:
    """当前屏幕上标题为「Basalt 启动器」的窗口列表。"""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    found: list = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value.strip() == TITLE:
                # 只认启动器自己的窗口：避免把资源管理器里同名文件夹/网页当成应用窗口
                cls = ctypes.create_unicode_buffer(128)
                user32.GetClassNameW(hwnd, cls, 128)
                if cls.value.startswith(("WindowsForms10", "Chrome_WidgetWin")):
                    found.append(hwnd)
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    return found


def focus_window(hwnd) -> bool:
    """把已有窗口切到前台；SetForegroundWindow 被拒绝时换 SwitchToThisWindow。"""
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


# ---------- WebView2 检测 ----------
def webview2_version() -> str:
    """已安装的 WebView2 Runtime 版本；没装返回空串。"""
    try:
        import winreg
    except Exception:      # noqa: BLE001
        winreg = None
    if winreg:
        for key, value in WEBVIEW2_KEYS:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, key) as handle:
                        version = str(winreg.QueryValueEx(handle, value)[0] or "")
                        if version:
                            return version
                except OSError:
                    continue
    for base in (r"C:\Program Files (x86)\Microsoft\EdgeWebView\Application",
                 r"C:\Program Files\Microsoft\EdgeWebView\Application"):
        try:
            for child in sorted(Path(base).iterdir(), reverse=True):
                if (child / "msedgewebview2.exe").is_file():
                    return child.name
        except OSError:
            continue
    return ""


def native_available() -> tuple[bool, str]:
    """内置窗口是否可用：WebView2 Runtime + pywebview/pythonnet 都能导入。"""
    if sys.platform != "win32":
        return False, "仅支持 Windows"
    version = webview2_version()
    if not version:
        return False, "没有安装 WebView2 Runtime"
    try:
        import clr  # noqa: F401
        import webview  # noqa: F401
    except Exception as exc:      # noqa: BLE001
        return False, f"缺少内置窗口依赖：{exc}"
    return True, version


# ---------- 打开方式 ----------
def open_browser(url: str) -> str:
    webbrowser.open(url)
    return "browser"


def open_edge(url: str, settings: dict) -> str:
    """Edge 应用窗口；Edge 不在或没等到窗口就退回默认浏览器。"""
    edge = find_edge()
    if not edge:
        log("没有找到 Edge，改用默认浏览器")
        return open_browser(url)

    profile = cfg.DATA_DIR / "edge-profile"
    profile.mkdir(parents=True, exist_ok=True)
    # 抑制首次运行：Chromium 看到这个标记就不再走首启向导/导入流程
    try:
        (profile / "First Run").write_text("", encoding="utf-8")
    except OSError:
        pass
    width, height = window_size()
    args = [
        edge,
        f"--app={url}",
        f"--window-size={width},{height}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-extensions",
        "--disable-component-update",
        "--disable-background-networking",
        "--disable-features=msEdgeSidebarV2,Translate,msEdgeFirstRunExperience",
        "--disable-background-mode",
    ]
    try:
        subprocess.Popen(args, close_fds=True)
    except OSError as exc:
        log(f"Edge 启动失败，改用默认浏览器：{exc}")
        return open_browser(url)

    deadline = time.time() + 6
    while time.time() < deadline:
        windows = app_windows()
        if windows:
            focus_window(windows[0])
            return "edge"
        time.sleep(0.3)
    log("没有等到 Edge 窗口，改用默认浏览器打开界面")
    return open_browser(url)


def open_native(url: str, settings: dict) -> None:
    """WebView2 原生窗口；阻塞到窗口关闭。"""
    import webview as wv

    wv.settings["SHOW_DEFAULT_MENUS"] = False
    wv.settings["ALLOW_DOWNLOADS"] = False
    wv.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    wv.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False

    storage = cfg.DATA_DIR / "webview2"
    storage.mkdir(parents=True, exist_ok=True)
    icon = cfg.WEB_DIR / "icon.ico"
    width, height = window_size()
    # pywebview 按物理像素建窗，WebView2 又按显示器 DPI 设 DPR；
    # 这里把 DIP 尺寸乘上缩放，页面才不会被放大到只露出左上角。
    scale = dpi_scale()
    user32 = ctypes.windll.user32
    screen_w = user32.GetSystemMetrics(0)
    screen_h = user32.GetSystemMetrics(1)
    phys_w = min(int(width * scale), max(800, screen_w - 40))
    phys_h = min(int(height * scale), max(600, screen_h - 80))
    wv.create_window(
        TITLE, url,
        width=phys_w, height=phys_h,
        min_size=(int(900 * scale), int(600 * scale)),
        background_color="#f7f8fa",
    )
    log(f"窗口模式：内置 WebView2（DPI {dpi_scale():.2f}，窗口 {phys_w}x{phys_h}）")
    if icon.is_file():
        wv.start(private_mode=False, storage_path=str(storage), icon=str(icon))
    else:
        wv.start(private_mode=False, storage_path=str(storage))


def open_window(url: str, settings: dict) -> str:
    """按设置打开窗口；返回实际使用的方式。

    webview：阻塞到窗口关闭再返回；edge / browser / none：立即返回。
    """
    mode = str((settings or {}).get("window_mode") or "webview").strip().lower()
    if mode not in ("webview", "edge", "browser", "none"):
        mode = "webview"
    if mode == "none":
        log("窗口设置：不自动打开（仅后台服务）")
        return "none"

    if mode == "browser":
        log("窗口模式：默认浏览器标签")
        return open_browser(url)

    if mode == "webview":
        ok, why = native_available()
        if ok:
            try:
                open_native(url, settings)
                return "webview"
            except Exception as exc:      # noqa: BLE001
                log(f"内置窗口启动失败（{exc}），改用 Edge 应用窗口")
        else:
            log(f"内置窗口不可用（{why}），改用 Edge 应用窗口")

    return open_edge(url, settings)
