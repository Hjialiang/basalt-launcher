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


def _winforms_close_action(language: str = "zh-CN", log=None) -> tuple[str | None, bool]:
    """Use the already-loaded WinForms runtime (via pywebview) for a dialog with a checkbox."""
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
        title = "Close Basalt Launcher?"
        instruction = "What should happen when the window is closed?"
        content = (
            "Exit and stop engine: exit the launcher, stop the engine it started and release the model's VRAM/RAM.\n\n"
            "Minimize to tray: hide the window; the launcher and engine keep running so you can reopen from the tray icon."
        )
        b_exit = "Exit and stop engine (release resources)"
        b_tray = "Minimize to system tray"
        verification = "Don't ask again (remember my choice)"
    else:
        title = "关闭 Basalt 启动器？"
        instruction = "请选择关闭窗口后的行为："
        content = (
            "退出并停止引擎：退出启动器，同时停止由启动器启动的引擎，释放大模型占用的显存和内存。\n\n"
            "最小化到系统托盘：隐藏窗口，启动器和引擎继续在后台运行，可从托盘图标重新打开窗口。"
        )
        b_exit = "退出并停止引擎（释放所有资源）"
        b_tray = "最小化到系统托盘"
        verification = "下次不再提醒（记住我的选择）"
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
            from System.Drawing import ContentAlignment, FontStyle, SystemFonts
        except Exception:      # noqa: BLE001
            ContentAlignment = FontStyle = SystemFonts = None

        form = WF.Form()
        form.Text = title
        form.FormBorderStyle = WF.FormBorderStyle.FixedDialog
        form.StartPosition = WF.FormStartPosition.CenterScreen
        form.MaximizeBox = False
        form.MinimizeBox = False
        form.ShowInTaskbar = False
        form.TopMost = True
        form.ClientSize = wf.Size(_px(640), _px(300))
        try:
            if SystemFonts is not None:
                form.Font = SystemFonts.MessageBoxFont
        except Exception:      # noqa: BLE001
            pass

        def label(text: str, y: int, h: int, bold: bool = False):
            lab = WF.Label()
            lab.Text = text
            lab.AutoSize = False
            lab.Location = wf.Point(_px(20), _px(y))
            lab.Size = wf.Size(_px(600), _px(h))
            if bold:
                try:
                    if FontStyle is not None:
                        lab.Font = wf.Font(form.Font, FontStyle.Bold)
                except Exception:      # noqa: BLE001
                    pass
            form.Controls.Add(lab)
            return lab

        label(instruction, 16, 28, True)
        body = label(content, 50, 112)
        if ContentAlignment is not None:
            body.TextAlign = ContentAlignment.MiddleLeft
        remember = WF.CheckBox()
        remember.Text = verification
        remember.AutoSize = True
        remember.Location = wf.Point(_px(20), _px(172))
        form.Controls.Add(remember)
        btn_exit = WF.Button()
        btn_exit.Text = b_exit
        btn_exit.AutoSize = False
        btn_exit.Size = wf.Size(_px(300), _px(38))
        btn_exit.Location = wf.Point(_px(20), _px(236))
        btn_exit.DialogResult = WF.DialogResult.Yes
        form.Controls.Add(btn_exit)
        btn_tray = WF.Button()
        btn_tray.Text = b_tray
        btn_tray.AutoSize = False
        btn_tray.Size = wf.Size(_px(280), _px(38))
        btn_tray.Location = wf.Point(_px(340), _px(236))
        btn_tray.DialogResult = WF.DialogResult.No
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
    except Exception:      # noqa: BLE001
        return None, False


# WinForms dialog has a real checkbox on every supported Windows version.
# Keep ask_close_action as the public entry point.
def ask_close_action(parent_hwnd=None, language: str = "zh-CN", log=None) -> tuple[str | None, bool]:
    return _winforms_close_action(language, log=log)
