"""Windows 托盘图标与窗口关闭提示（ctypes，无第三方依赖）。"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32
else:      # pragma: no cover - the launcher is Windows-only
    user32 = shell32 = kernel32 = None

WM_APP = 0x8000
WM_TRAY = WM_APP + 1
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
MF_STRING = 0x0000
TPM_RIGHTBUTTON = 0x0002
TPM_TOPALIGN = 0x0000
TPM_RETURNCMD = 0x0100

NIM_ADD = 0
NIM_DELETE = 2
NIF_MESSAGE = 1
NIF_ICON = 2
NIF_TIP = 4
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", _GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND), ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD), ("pt", wintypes.POINT),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _setup_prototypes() -> None:
    if not IS_WINDOWS:
        return
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.GetMessageW.argtypes = [ctypes.POINTER(_MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(_MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(_MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.LoadImageW.argtypes = [
        wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user32.LoadIconW.restype = wintypes.HICON
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL


_setup_prototypes()


class TrayIcon:
    """在后台线程里创建一个隐藏窗口，用 Shell_NotifyIconW 显示托盘图标。"""

    def __init__(self, icon_path: str | Path | None = None, *,
                 on_open=None, on_exit=None, language: str = "zh-CN", log=None) -> None:
        self._icon_path = str(icon_path) if icon_path else ""
        self._on_open = on_open
        self._on_exit = on_exit
        self._language = language
        self._log = log or (lambda _msg: None)
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._hwnd = None
        self._hicon = None
        self._owner_icon = False
        self._visible = False
        self._stopping = False
        self._class_name = f"BasaltLauncherTray_{id(self):x}"
        self._wndproc_cb = WNDPROC(self._wndproc)
        self._taskbar_created = 0
        self._nid = NOTIFYICONDATAW()
        self._nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        self._nid.uID = 1
        self._nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        self._nid.uCallbackMessage = WM_TRAY

    def _en(self) -> bool:
        return str(self._language or "").lower().startswith("en")

    def start(self) -> bool:
        if not IS_WINDOWS:
            return False
        if self._thread and self._thread.is_alive():
            return bool(self._hwnd)
        self._thread = threading.Thread(target=self._run, name="basalt-tray", daemon=True)
        self._thread.start()
        self._ready.wait(4.0)
        return bool(self._hwnd)

    def _load_icon(self):
        if self._icon_path and Path(self._icon_path).is_file():
            handle = user32.LoadImageW(None, self._icon_path, IMAGE_ICON, 0, 0,
                                       LR_LOADFROMFILE | 0x0040)      # LR_DEFAULTSIZE
            if handle:
                self._owner_icon = True
                return handle
        return user32.LoadIconW(None, ctypes.c_void_p(32512))       # IDI_APPLICATION

    def _run(self) -> None:
        try:
            hinst = kernel32.GetModuleHandleW(None)
            wc = _WNDCLASSW()
            wc.lpfnWndProc = self._wndproc_cb
            wc.hInstance = hinst
            wc.lpszClassName = self._class_name
            if not user32.RegisterClassW(ctypes.byref(wc)):
                self._ready.set()
                return
            self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
            hwnd = user32.CreateWindowExW(0, self._class_name, "BasaltLauncherTray", 0,
                                           0, 0, 0, 0, None, None, hinst, None)
            if not hwnd:
                self._ready.set()
                return
            self._hwnd = int(hwnd)
            self._hicon = self._load_icon()
            self._nid.hWnd = hwnd
            self._nid.hIcon = self._hicon
            self._nid.szTip = "Basalt Launcher" if self._en() else "Basalt 启动器"
            self._ready.set()
            msg = _MSG()
            while True:
                got = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if got <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:      # noqa: BLE001
            self._log(f"托盘线程异常：{exc}")
        finally:
            self._ready.set()
            self._cleanup()

    def _cleanup(self) -> None:
        if not IS_WINDOWS:
            return
        if self._visible:
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            except Exception:      # noqa: BLE001
                pass
            self._visible = False
        if self._hicon and self._owner_icon:
            try:
                user32.DestroyIcon(self._hicon)
            except Exception:      # noqa: BLE001
                pass
        self._hicon = None
        if self._hwnd:
            try:
                user32.UnregisterClassW(self._class_name, kernel32.GetModuleHandleW(None))
            except Exception:      # noqa: BLE001
                pass

    def _call(self, callback) -> None:
        if callback is None:
            return
        try:
            callback()
        except Exception as exc:      # noqa: BLE001
            self._log(f"托盘回调异常：{exc}")

    def _show_menu(self, hwnd) -> None:
        menu = user32.CreatePopupMenu()
        if not menu:
            return
        open_text = "Open Basalt Launcher" if self._en() else "打开 Basalt 启动器"
        exit_text = "Exit and stop engine" if self._en() else "退出启动器并停止引擎"
        user32.AppendMenuW(menu, MF_STRING, 1, open_text)
        user32.AppendMenuW(menu, MF_STRING, 2, exit_text)
        pt = _POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        cmd = user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_TOPALIGN,
                                    pt.x, pt.y, 0, hwnd, None)
        user32.PostMessageW(hwnd, 0, 0, 0)
        user32.DestroyMenu(menu)
        if cmd == 1:
            self._call(self._on_open)
        elif cmd == 2:
            self._call(self._on_exit)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_TRAY and self._visible:
                event = int(lparam) & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self._call(self._on_open)
                elif event == WM_RBUTTONUP:
                    self._show_menu(hwnd)
                return 0
            if msg == self._taskbar_created and self._visible:
                self._visible = False
                self._notify_add()
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:      # noqa: BLE001
            pass
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _notify_add(self) -> bool:
        if not self._hwnd:
            return False
        if shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid)):
            self._visible = True
            return True
        return False

    def show(self) -> bool:
        if not IS_WINDOWS:
            return False
        if self._visible:
            return True
        if not self.start():
            return False
        return self._notify_add()

    def hide(self) -> None:
        if IS_WINDOWS and self._visible:
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))
            except Exception:      # noqa: BLE001
                pass
            self._visible = False

    def stop(self) -> None:
        if not IS_WINDOWS:
            return
        self._stopping = True
        self.hide()
        if self._hwnd:
            try:
                user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            except Exception:      # noqa: BLE001
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)


def language_for(settings: dict) -> str:
    loc = str((settings or {}).get("locale") or "auto").strip()
    return loc if loc and loc != "auto" else "zh-CN"


def _winforms_close_action(language: str = "zh-CN", log=None, icon_path=None,
                           theme: str | None = None) -> tuple[str | None, bool]:
    """Use the already-loaded WinForms runtime (via pywebview) for a compact styled dialog."""
    try:
        from webview.platforms import winforms as wf
        WF = wf.WinForms
    except Exception as exc:      # noqa: BLE001
        if log is not None:
            try:
                log(f"关闭提示框失败：{exc}")
            except Exception:      # noqa: BLE001
                pass
        return None, False
    en = str(language or "").lower().startswith("en")
    if en:
        title = "Basalt Launcher · Close window"
        instruction = "When closing the window:"
        brand = "Basalt Launcher"
        b_exit = "Exit and stop engine"
        b_tray = "Minimize to tray"
        verification = "Don't ask again"
    else:
        title = "Basalt 启动器 · 关闭窗口"
        instruction = "关闭窗口时"
        brand = "Basalt 启动器"
        b_exit = "退出并停止引擎"
        b_tray = "最小化到系统托盘"
        verification = "下次不再提醒"
    try:
        scale = 1.0
        try:
            if IS_WINDOWS:
                dpi = user32.GetDpiForSystem() or 96
                scale = max(1.0, float(dpi) / 96.0)
        except Exception:      # noqa: BLE001
            scale = 1.0

        def _px(n: int) -> int:
            return int(round(n * scale))

        try:
            from System.Drawing import Color, ContentAlignment, Font, FontStyle, Icon, SystemFonts
        except Exception:      # noqa: BLE001
            Color = ContentAlignment = Font = FontStyle = Icon = SystemFonts = None

        def col(rgb):
            if Color is None:
                return None
            try:
                return Color.FromArgb(*rgb)
            except Exception:      # noqa: BLE001
                return None

        def font(size, bold=False):
            try:
                if Font is not None and FontStyle is not None:
                    style = FontStyle.Bold if bold else FontStyle.Regular
                    return Font("Microsoft YaHei UI", float(size), style)
            except Exception:      # noqa: BLE001
                pass
            try:
                if Font is not None and FontStyle is not None and form.Font is not None:
                    style = FontStyle.Bold if bold else FontStyle.Regular
                    return wf.Font(form.Font, style)
            except Exception:      # noqa: BLE001
                pass
            return None

        theme_name = str(theme or "").strip().lower()
        if theme_name in ("dark", "night"):
            dark = True
        elif theme_name == "light":
            dark = False
        else:
            dark = False
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                    value, _typ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                    dark = int(value) == 0
            except Exception:      # noqa: BLE001
                dark = False
        if dark:
            bg = col((24, 26, 32)) or wf.Color.Black
            ink = col((241, 245, 249)) or wf.Color.White
            muted = col((148, 163, 184)) or wf.Color.LightGray
            accent = col((59, 130, 246)) or wf.Color.RoyalBlue
            border = col((71, 85, 105)) or wf.Color.DimGray
            secondary_bg = col((31, 41, 55)) or wf.Color.Black
            hover_bg = col((51, 65, 85)) or wf.Color.DimGray
            pressed_bg = col((30, 41, 59)) or wf.Color.Black
        else:
            bg = col((247, 248, 250)) or wf.Color.White
            ink = col((15, 23, 42)) or wf.Color.Black
            muted = col((100, 116, 139)) or wf.Color.Gray
            accent = col((37, 99, 235)) or wf.Color.RoyalBlue
            border = col((203, 213, 225)) or wf.Color.LightGray
            secondary_bg = wf.Color.White
            hover_bg = col((241, 245, 249)) or wf.Color.WhiteSmoke
            pressed_bg = col((226, 232, 240)) or wf.Color.LightGray

        form = WF.Form()
        form.Text = title
        form.BackColor = bg
        form.FormBorderStyle = WF.FormBorderStyle.FixedDialog
        form.StartPosition = WF.FormStartPosition.CenterScreen
        form.MaximizeBox = False
        form.MinimizeBox = False
        form.ShowInTaskbar = False
        form.TopMost = True
        form.ClientSize = wf.Size(_px(480), _px(158))
        try:
            if SystemFonts is not None:
                form.Font = SystemFonts.MessageBoxFont
        except Exception:      # noqa: BLE001
            pass

        x_text = 34
        accent_bar = WF.Panel()
        accent_bar.Size = wf.Size(_px(4), _px(28))
        accent_bar.Location = wf.Point(_px(20), _px(14))
        accent_bar.BackColor = accent
        form.Controls.Add(accent_bar)

        title_lab = WF.Label()
        title_lab.Text = instruction
        title_lab.AutoSize = False
        title_lab.Location = wf.Point(_px(x_text), _px(12))
        title_lab.Size = wf.Size(_px(480 - x_text - 20), _px(26))
        title_lab.ForeColor = ink
        title_lab.BackColor = bg
        title_lab.TextAlign = ContentAlignment.MiddleLeft if ContentAlignment is not None else title_lab.TextAlign
        f = font(12, True)
        if f is not None:
            title_lab.Font = f
        form.Controls.Add(title_lab)

        brand_lab = WF.Label()
        brand_lab.Text = brand
        brand_lab.AutoSize = False
        brand_lab.Location = wf.Point(_px(x_text), _px(39))
        brand_lab.Size = wf.Size(_px(480 - x_text - 20), _px(18))
        brand_lab.ForeColor = muted
        brand_lab.BackColor = bg
        f = font(9)
        if f is not None:
            brand_lab.Font = f
        form.Controls.Add(brand_lab)

        remember = WF.CheckBox()
        remember.Text = verification
        remember.AutoSize = True
        remember.Location = wf.Point(_px(20), _px(68))
        remember.ForeColor = muted
        remember.BackColor = bg
        f = font(9)
        if f is not None:
            remember.Font = f
        form.Controls.Add(remember)

        btn_exit = WF.Button()
        btn_exit.Text = b_exit
        btn_exit.AutoSize = False
        btn_exit.Size = wf.Size(_px(215), _px(38))
        btn_exit.Location = wf.Point(_px(20), _px(104))
        btn_exit.FlatStyle = WF.FlatStyle.Flat
        btn_exit.BackColor = secondary_bg
        btn_exit.ForeColor = ink
        btn_exit.FlatAppearance.BorderColor = border
        btn_exit.FlatAppearance.BorderSize = 1
        btn_exit.FlatAppearance.MouseOverBackColor = hover_bg
        btn_exit.FlatAppearance.MouseDownBackColor = pressed_bg
        btn_exit.DialogResult = WF.DialogResult.Yes
        f = font(9.5)
        if f is not None:
            btn_exit.Font = f
        form.Controls.Add(btn_exit)

        btn_tray = WF.Button()
        btn_tray.Text = b_tray
        btn_tray.AutoSize = False
        btn_tray.Size = wf.Size(_px(215), _px(38))
        btn_tray.Location = wf.Point(_px(245), _px(104))
        btn_tray.FlatStyle = WF.FlatStyle.Flat
        btn_tray.BackColor = accent
        btn_tray.ForeColor = wf.Color.White
        btn_tray.FlatAppearance.BorderSize = 0
        btn_tray.FlatAppearance.MouseOverBackColor = col((29, 78, 216)) or accent
        btn_tray.FlatAppearance.MouseDownBackColor = col((30, 64, 175)) or accent
        btn_tray.DialogResult = WF.DialogResult.No
        f = font(9.5, True)
        if f is not None:
            btn_tray.Font = f
        form.Controls.Add(btn_tray)
        form.AcceptButton = btn_tray
        result = form.ShowDialog()
        checked = False
        try:
            checked = bool(remember.Checked)
        except Exception:      # noqa: BLE001
            pass
        try:
            form.Dispose()
        except Exception:      # noqa: BLE001
            pass
        if result == WF.DialogResult.Yes:
            return "exit", checked
        if result == WF.DialogResult.No:
            return "tray", checked
        return None, checked
    except Exception as exc:      # noqa: BLE001
        if log is not None:
            try:
                log(f"关闭提示框失败：{exc}")
            except Exception:      # noqa: BLE001
                pass
        return None, False


# WinForms dialog has a real checkbox on every supported Windows version.
# Keep ask_close_action as the public entry point.
def ask_close_action(parent_hwnd=None, language: str = "zh-CN", log=None, icon_path=None,
                     theme: str | None = None) -> tuple[str | None, bool]:
    return _winforms_close_action(language, log=log, icon_path=icon_path, theme=theme)
