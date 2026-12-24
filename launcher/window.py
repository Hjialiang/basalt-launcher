"""启动器窗口层：优先 WebView2 原生窗口，回退 Edge 应用窗口 / 默认浏览器。"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
import urllib.request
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
    """主屏缩放（日志/兼容用）。"""
    try:
        return float(_primary_monitor().get("scale") or 1.0)
    except Exception:      # noqa: BLE001
        return 1.0


# ---------- 显示器 / 窗口几何 ----------
class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


def _monitor_dpi(hmon) -> int:
    try:
        dx = wintypes.UINT()
        dy = wintypes.UINT()
        if ctypes.windll.shcore.GetDpiForMonitor(
                hmon, 0, ctypes.byref(dx), ctypes.byref(dy)) == 0 and dx.value:
            return int(dx.value)
    except Exception:      # noqa: BLE001
        pass
    try:
        return int(ctypes.windll.user32.GetDpiForSystem() or 96)
    except Exception:      # noqa: BLE001
        return 96


def monitors() -> list[dict]:
    """所有显示器的物理边界、工作区、DPI、缩放。"""
    if sys.platform != "win32":
        return [{"device": "", "primary": True, "bounds": (0, 0, 1920, 1040),
                 "work": (0, 0, 1920, 1040), "dpi": 96, "scale": 1.0}]
    user32 = ctypes.windll.user32
    out: list[dict] = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                   ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def callback(hmon, _hdc, _rect, _data):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        try:
            ok = user32.GetMonitorInfoW(hmon, ctypes.byref(info))
        except Exception:      # noqa: BLE001
            ok = False
        if ok:
            m = info.rcMonitor
            w = info.rcWork
            dpi = _monitor_dpi(hmon)
            out.append({
                "device": str(info.szDevice),
                "primary": bool(info.dwFlags & 1),
                "bounds": (int(m.left), int(m.top), int(m.right - m.left), int(m.bottom - m.top)),
                "work": (int(w.left), int(w.top), int(w.right - w.left), int(w.bottom - w.top)),
                "dpi": dpi,
                "scale": max(1.0, dpi / 96.0),
            })
        return True

    try:
        user32.EnumDisplayMonitors(0, 0, enum_proc(callback), 0)
    except Exception:      # noqa: BLE001
        out = []
    if not out:
        out = [{"device": "", "primary": True, "bounds": (0, 0, 1280, 720),
                "work": (0, 0, 1280, 680), "dpi": 96, "scale": 1.0}]
    return out


def _primary_monitor() -> dict:
    mons = monitors()
    for m in mons:
        if m.get("primary"):
            return m
    return mons[0]


def _monitor_at(mons: list[dict], x: int, y: int) -> dict:
    for m in mons:
        bx, by, bw, bh = m["bounds"]
        if bx <= x < bx + bw and by <= y < by + bh:
            return m
    for m in mons:
        if m.get("primary"):
            return m
    return mons[0]


def _monitor_for_saved(saved: dict, mons: list[dict]) -> dict:
    device = str(saved.get("monitor") or "").lower()
    if device:
        for m in mons:
            if str(m.get("device") or "").lower() == device:
                return m
    # 保存的显示器已经不在：回主屏，位置由 _saved_rect 再夹到工作区
    for m in mons:
        if m.get("primary"):
            return m
    return mons[0]


def _fit_size(monitor: dict, saved: dict | None = None) -> tuple[int, int]:
    """按显示器工作区算窗口尺寸（DIP）：不超出工作区，也不让固定下限把窗口撑爆。"""
    work_w, work_h = monitor["work"][2], monitor["work"][3]
    scale = max(1.0, float(monitor.get("scale") or 1.0))
    work_w_dip = work_w / scale
    work_h_dip = work_h / scale
    avail_w = max(320, int(work_w_dip - 24))
    avail_h = max(240, int(work_h_dip - 48))
    width = height = 0
    if saved:
        try:
            width = int(saved.get("width") or 0)
            height = int(saved.get("height") or 0)
        except (TypeError, ValueError):
            width = height = 0
    if width <= 0 or height <= 0:
        width = int(work_w_dip * 0.9)
        height = int(work_h_dip * 0.86)
    width = max(min(720, avail_w), min(1560, width, avail_w))
    height = max(min(480, avail_h), min(1020, height, avail_h))
    return int(width), int(height)


def _saved_geometry(settings: dict) -> dict:
    geo = (settings or {}).get("window_geometry")
    if not isinstance(geo, dict):
        return {}
    try:
        if int(geo.get("width") or 0) > 0 and int(geo.get("height") or 0) > 0:
            return geo
    except (TypeError, ValueError):
        pass
    return {}


def _saved_rect(saved: dict, monitor: dict) -> tuple[int, int, int, int, int, int]:
    """把保存的 DIP 几何换算到目标显示器工作区的物理像素。"""
    width_dip, height_dip = _fit_size(monitor, saved)
    scale = max(1.0, float(monitor.get("scale") or 1.0))
    wx, wy, ww, wh = monitor["work"]
    w_phys = min(int(round(width_dip * scale)), ww)
    h_phys = min(int(round(height_dip * scale)), wh)
    try:
        x_dip = int(saved.get("x") or 0)
        y_dip = int(saved.get("y") or 0)
    except (TypeError, ValueError):
        x_dip = y_dip = 0
    x_phys = wx + int(round(x_dip * scale))
    y_phys = wy + int(round(y_dip * scale))
    x_phys = max(wx, min(x_phys, wx + ww - w_phys))
    y_phys = max(wy, min(y_phys, wy + wh - h_phys))
    return x_phys, y_phys, w_phys, h_phys, width_dip, height_dip


def _own_window(include_hidden: bool = False) -> int:
    """当前进程的 WebView2 窗口（标题 + 窗口类 + 进程号过滤）。"""
    if sys.platform != "win32":
        return 0
    user32 = ctypes.windll.user32
    pid = os.getpid()
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found: list[int] = []

    def callback(hwnd, _lparam):
        if not include_hidden and not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if not n:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        if buf.value.strip() != TITLE:
            return True
        cls = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls, 128)
        proc_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
        if proc_id.value == pid and cls.value.startswith("WindowsForms10"):
            found.append(int(hwnd))
        return True

    try:
        user32.EnumWindows(enum_proc(callback), 0)
    except Exception:      # noqa: BLE001
        return 0
    return found[0] if found else 0


def _window_rect(hwnd) -> tuple[int, int, int, int] | None:
    try:
        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top)
    except Exception:      # noqa: BLE001
        pass
    return None


def _place_window(rect: tuple[int, int, int, int]) -> None:
    """按物理像素把窗口放到保存的位置（跨屏/混合 DPI 时比 DIP 参数更可靠）。"""
    x, y, w, h = rect
    user32 = ctypes.windll.user32
    deadline = time.time() + 3.0
    while time.time() < deadline:
        hwnd = _own_window()
        if hwnd:
            for _ in range(4):
                try:
                    user32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0004 | 0x0010)
                except Exception:      # noqa: BLE001
                    return
                time.sleep(0.15)
                current = _window_rect(hwnd)
                if not current or not _own_window():
                    return
                if current == (x, y, w, h):
                    return
                hwnd = _own_window()
                if not hwnd:
                    return
            return
        time.sleep(0.05)


def _track_geometry(stop, box: dict) -> None:
    """轮询窗口的正常状态几何，窗口关闭后写进设置。"""
    user32 = ctypes.windll.user32
    while not stop.is_set():
        try:
            hwnd = _own_window()
            if hwnd and not user32.IsIconic(hwnd) and not user32.IsZoomed(hwnd):
                rect = _window_rect(hwnd)
                if rect:
                    cx = rect[0] + rect[2] // 2
                    cy = rect[1] + rect[3] // 2
                    mon = _monitor_at(monitors(), cx, cy)
                    try:
                        dpi = int(user32.GetDpiForWindow(hwnd) or 96)
                    except Exception:      # noqa: BLE001
                        dpi = int(mon.get("dpi") or 96)
                    scale = max(1.0, dpi / 96.0)
                    wx, wy = mon["work"][0], mon["work"][1]
                    box["geometry"] = {
                        "width": int(round(rect[2] / scale)),
                        "height": int(round(rect[3] / scale)),
                        "x": int(round((rect[0] - wx) / scale)),
                        "y": int(round((rect[1] - wy) / scale)),
                        "monitor": str(mon.get("device") or ""),
                    }
        except Exception:      # noqa: BLE001
            pass
        stop.wait(0.4)


def window_size() -> tuple[int, int]:
    """默认窗口尺寸（DIP），按主屏工作区计算。"""
    try:
        return _fit_size(_primary_monitor(), None)
    except Exception:      # noqa: BLE001
        return 1280, 860


def app_windows(include_hidden: bool = False) -> list:
    """当前屏幕上标题为「Basalt 启动器」的窗口列表。"""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    found: list = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not include_hidden and not user32.IsWindowVisible(hwnd):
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
        if not user32.IsWindowVisible(hwnd):
            user32.ShowWindow(hwnd, 5)      # SW_SHOW (a window hidden by pywebview)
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


def open_native(url: str, settings: dict, start_in_tray: bool = False) -> None:
    """WebView2 原生窗口；阻塞到窗口关闭。"""
    import webview as wv

    wv.settings["SHOW_DEFAULT_MENUS"] = False
    wv.settings["ALLOW_DOWNLOADS"] = False
    wv.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    wv.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False

    storage = cfg.DATA_DIR / "webview2"
    storage.mkdir(parents=True, exist_ok=True)
    icon = cfg.WEB_DIR / "icon.ico"

    mons = monitors()
    saved = _saved_geometry(settings)
    if saved:
        monitor = _monitor_for_saved(saved, mons)
        target_rect = _saved_rect(saved, monitor)
        width, height = target_rect[4], target_rect[5]
    else:
        monitor = _primary_monitor()
        width, height = _fit_size(monitor, None)
        scale = max(1.0, float(monitor.get("scale") or 1.0))
        wx, wy, ww, wh = monitor["work"]
        w_phys = min(int(round(width * scale)), ww)
        h_phys = min(int(round(height * scale)), wh)
        x_phys = wx + max(0, (ww - w_phys) // 2)
        y_phys = wy + max(0, (wh - h_phys) // 2)
        target_rect = (x_phys, y_phys, w_phys, h_phys, width, height)
    min_size = (min(900, width), min(480, height))
    window = wv.create_window(
        TITLE, url,
        width=width, height=height,
        min_size=min_size,
        hidden=bool(start_in_tray),
        background_color="#f7f8fa",
    )
    log(f"窗口模式：内置 WebView2（{monitor.get('device') or '主屏'}，"
        f"缩放 {monitor.get('scale', 1.0):.2f}，尺寸 {width}x{height} DIP）")

    # ---------- 关闭窗口：询问 / 退出并停止引擎 / 最小化到托盘 ----------
    closing_state = {"exiting": False, "hwnd": 0}
    tray = None

    def _window_handle() -> int:
        hwnd = _own_window(include_hidden=True)
        if hwnd:
            closing_state["hwnd"] = hwnd
        return hwnd

    def _restore_from_tray() -> None:
        hwnd = closing_state.get("hwnd") or _window_handle()
        if hwnd:
            u32 = ctypes.windll.user32
            u32.ShowWindow(hwnd, 9)       # SW_RESTORE
            u32.ShowWindow(hwnd, 5)       # SW_SHOW
            u32.SetForegroundWindow(hwnd)
        try:
            window.show()
        except Exception as exc:      # noqa: BLE001
            log(f"从托盘恢复窗口失败：{exc}")

    def _exit_from_tray() -> None:
        closing_state["exiting"] = True
        if tray is not None:
            tray.hide()
        _request_launcher_quit()
        try:
            window.destroy()
        except Exception as exc:      # noqa: BLE001
            log(f"从托盘退出失败：{exc}")

    def _ensure_tray():
        nonlocal tray
        if tray is None:
            from . import tray as tray_mod
            tray = tray_mod.TrayIcon(icon, on_open=_restore_from_tray, on_exit=_exit_from_tray,
                                     language=tray_mod.language_for(settings), log=log)
        return tray

    def _request_launcher_quit() -> None:
        """让拥有 HTTP 服务/引擎的实例（可能是 --autostart 进程）优雅退出。"""
        try:
            req = urllib.request.Request(
                url.rstrip("/") + "/api/launcher/quit", data=b"{}",
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=4) as resp:
                resp.read()
        except Exception as exc:      # noqa: BLE001
            log(f"通知启动器退出失败：{exc}")

    def _on_closing():
        if closing_state["exiting"]:
            return True
        try:
            current = cfg.load()
        except Exception:      # noqa: BLE001
            current = settings
        action = str(current.get("window_close_action") or "ask").strip().lower()
        if action not in ("ask", "exit", "tray"):
            action = "ask"
        if action == "ask":
            from . import tray as tray_mod
            choice, remember = tray_mod.ask_close_action(_window_handle(), tray_mod.language_for(current),
                                                         log=log, icon_path=icon, theme=current.get("theme"))
            if choice not in ("exit", "tray"):
                return False
            if remember:
                try:
                    current["window_close_action"] = choice
                    cfg.save(current)
                    log("关闭窗口行为已记住：" + ("退出并停止引擎" if choice == "exit" else "最小化到托盘"))
                except Exception as exc:      # noqa: BLE001
                    log(f"保存关闭窗口行为失败：{exc}")
            action = choice
        if action == "tray":
            try:
                t = _ensure_tray()
                if t.show():
                    hwnd = _window_handle()
                    if hwnd:
                        ctypes.windll.user32.ShowWindow(hwnd, 0)      # SW_HIDE
                    log("窗口已最小化到系统托盘")
                    return False
            except Exception as exc:      # noqa: BLE001
                log(f"最小化到托盘失败：{exc}")
            log("系统托盘不可用，改为直接退出")
        closing_state["exiting"] = True
        _request_launcher_quit()
        return True

    try:
        window.events.closing += _on_closing
    except Exception as exc:      # noqa: BLE001
        log(f"注册窗口关闭事件失败：{exc}")

    pending_show = False
    if start_in_tray:
        try:
            t = _ensure_tray()
            if t.show():
                log("开机自启：窗口已放到系统托盘")
            else:
                pending_show = True
                log("系统托盘图标创建失败，改为显示窗口")
        except Exception as exc:      # noqa: BLE001
            pending_show = True
            log(f"系统托盘初始化失败：{exc}，改为显示窗口")

    stop = threading.Event()
    box: dict = {}
    tracker = threading.Thread(target=_track_geometry, args=(stop, box), daemon=True)
    tracker.start()
    def _after_start():
        if target_rect:
            _place_window(target_rect[:4])
        hwnd = _own_window(include_hidden=True)
        if hwnd:
            closing_state["hwnd"] = hwnd
        if pending_show:
            try:
                window.show()
            except Exception as exc:      # noqa: BLE001
                log(f"显示窗口失败：{exc}")

    func = _after_start
    try:
        if icon.is_file():
            wv.start(private_mode=False, storage_path=str(storage), icon=str(icon), func=func)
        else:
            wv.start(private_mode=False, storage_path=str(storage), func=func)
    finally:
        if tray is not None:
            tray.stop()
        stop.set()
        tracker.join(timeout=1.0)
        geo = box.get("geometry")
        if geo:
            try:
                current = cfg.load()
                if current.get("window_geometry") != geo:
                    current["window_geometry"] = geo
                    cfg.save(current)
            except Exception:      # noqa: BLE001
                pass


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


def open_tray(url: str, settings: dict) -> str:
    """开机自启：创建 WebView2 窗口但隐藏，同时显示系统托盘图标。"""
    ok, why = native_available()
    if ok:
        try:
            open_native(url, settings, start_in_tray=True)
            return "webview"
        except Exception as exc:      # noqa: BLE001
            log(f"内置托盘窗口启动失败：{exc}")
    else:
        log(f"内置窗口不可用（{why}）")
    log("系统托盘窗口不可用，开机自启改为后台服务")
    return "none"
